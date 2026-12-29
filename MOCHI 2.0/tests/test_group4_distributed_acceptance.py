"""Distributed Group 4 acceptance: two isolated MOCHI hosts over HTTP.

The sender and receiver use separate persistent roots, identities, key stores,
prekey stores, replay ledgers, and application state. The receiver is the real
MochiApplication encrypted-intake facade behind the host-controlled HTTP
listener; no mock quarantine implementation is used.
"""
from __future__ import annotations

import base64
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mochi.agent_security import AgentMessageKeyRegistry, SignedAgentMessageGateway
from mochi.application import MochiApplication
from mochi.core import LessonLedger, MachineProtocol, MemoryStore, MochiRuntime
from mochi.replay_store import SQLiteReplayStore
from mochi.secure_agent_http import MESSAGE_PATH, create_secure_agent_http_server
from mochi.secure_agent_transport import (
    EncryptedAgentMessageTransport,
    OneTimePreKeyBundleDirectory,
    OneTimePreKeyVault,
)


class DistributedAgentAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        sender_root = root / "sender-host"
        receiver_root = root / "receiver-host"
        sender_root.mkdir()
        receiver_root.mkdir()
        self.sender_id = "research-node"
        self.receiver_id = "review-node"

        # Host A owns its signing identity and outbound public-prekey cache.
        self.sender_signing_key = Ed25519PrivateKey.generate()
        self.sender_keys = AgentMessageKeyRegistry(sender_root / "signing.json")
        self.sender_gateway = SignedAgentMessageGateway(
            self.sender_keys, replay_store=SQLiteReplayStore(sender_root / "replays.sqlite3"),
        )
        self.sender_directory = OneTimePreKeyBundleDirectory()
        self.sender_transport = EncryptedAgentMessageTransport(
            self.sender_directory.resolve_public,
        )

        # Host B owns its runtime, identity registry, recipient private prekeys,
        # replay database, quarantine inbox, memory and audit journal.
        self.receiver_signing_keys = AgentMessageKeyRegistry(
            receiver_root / "signing.json",
        )
        sender_public = base64.urlsafe_b64encode(
            self.sender_signing_key.public_key().public_bytes_raw(),
        ).decode("ascii")
        self.receiver_signing_keys.enroll(
            self.sender_id, sender_public, operator_authorized=True,
        )
        self.receiver_prekeys = OneTimePreKeyVault(maximum_per_agent=20)
        self.receiver_prekeys.replenish(self.receiver_id, count=4)
        self.sender_directory.import_bundles(
            self.receiver_id, self.receiver_prekeys.public_bundles(self.receiver_id),
        )

        self.runtime = MochiRuntime(
            memory=MemoryStore(receiver_root / "memory.json"),
            lessons=LessonLedger(receiver_root / "lessons.json"),
            audit_path=receiver_root / "audit.json",
            registry_path=receiver_root / "agents.json",
            rehabilitation_path=receiver_root / "rehabilitation.json",
        )
        self.runtime.introduce_agent(
            agent_id=self.sender_id,
            identity={"name": "Research Node", "role": "remote_specialist"},
        )
        self.receiver_gateway = SignedAgentMessageGateway(
            self.receiver_signing_keys,
            receiver_root / "legacy-replays.json",
            replay_store=SQLiteReplayStore(receiver_root / "replays.sqlite3"),
        )
        self.app = MochiApplication(self.runtime)
        self.app.configure_secure_agent_messages(
            self.receiver_signing_keys,
            recipient_id=self.receiver_id,
            encrypted_transport=EncryptedAgentMessageTransport(
                self.receiver_prekeys.resolve_public,
                self.receiver_prekeys,
            ),
        )
        self.server = None
        self.thread = None
        self._start_server()

    def tearDown(self):
        self._stop_server()
        self.temp.cleanup()

    def _start_server(self):
        self.server = create_secure_agent_http_server(self.app, host="127.0.0.1", port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def _stop_server(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            if self.thread is not None:
                self.thread.join(timeout=2)
            self.server = None
            self.thread = None

    def _packet(self, claim):
        envelope = MachineProtocol.create(
            "KNOWLEDGE_PROPOSAL",
            sender=self.sender_id,
            recipient=self.receiver_id,
            payload={"claim": claim, "source": "isolated-host-acceptance"},
        )
        signed = self.sender_gateway.sign(envelope, self.sender_signing_key)
        return self.sender_transport.seal(signed)

    def _post(self, packet):
        request = Request(
            self.base + MESSAGE_PATH,
            data=json.dumps(packet).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        return urlopen(request, timeout=3)

    def test_separate_hosts_exchange_encrypted_message_into_real_quarantine(self):
        packet = self._packet("A bounded finding from the remote research host.")
        self.assertNotIn("bounded finding", json.dumps(packet))

        with self._post(packet) as response:
            receipt = json.loads(response.read())
        self.assertEqual(response.status, 202)
        self.assertEqual(receipt["status"], "quarantined")
        self.assertEqual(receipt["trust"], "authenticated_untrusted")
        self.assertFalse(receipt["execution_authorized"])

        pending = self.app.list_secure_agent_messages(owner=self.sender_id)
        self.assertEqual(len(pending), 1)
        self.assertEqual(
            pending[0]["payload"]["claim"],
            "A bounded finding from the remote research host.",
        )
        self.assertEqual(pending[0]["status"], "pending_review")
        self.assertEqual(pending[0]["capabilities_granted"], [])
        self.assertFalse(pending[0]["execution_authorized"])
        self.assertEqual(self.runtime.memory.recall_agent(self.sender_id), [])

    def test_tampered_ciphertext_fails_closed_and_original_packet_remains_usable(self):
        packet = self._packet("Integrity must survive an untrusted network.")
        tampered = dict(packet)
        tampered["ciphertext"] = base64.urlsafe_b64encode(b"tampered-payload").decode("ascii")
        with self.assertRaises(HTTPError) as error:
            self._post(tampered)
        self.assertEqual(error.exception.code, 403)
        self.assertEqual(self.app.list_secure_agent_messages(), [])

        with self._post(packet) as response:
            receipt = json.loads(response.read())
        self.assertEqual(receipt["status"], "quarantined")
        self.assertEqual(len(self.app.list_secure_agent_messages()), 1)

    def test_duplicate_delivery_is_rejected_without_duplicate_quarantine(self):
        packet = self._packet("This message must be accepted at most once.")
        with self._post(packet):
            pass
        with self.assertRaises(HTTPError) as error:
            self._post(packet)
        self.assertEqual(error.exception.code, 403)
        self.assertEqual(len(self.app.list_secure_agent_messages()), 1)

    def test_network_disconnect_can_retry_same_packet_after_listener_returns(self):
        packet = self._packet("A transient outage must not corrupt the sender packet.")
        self._stop_server()
        with self.assertRaises(URLError):
            self._post(packet)

        # Restart only the receiver's listener: its prekey and replay stores
        # remain intact, so the unconsumed packet can be delivered safely.
        self._start_server()
        with self._post(packet) as response:
            receipt = json.loads(response.read())
        self.assertEqual(receipt["status"], "quarantined")
        self.assertEqual(len(self.app.list_secure_agent_messages()), 1)

    def test_revoked_sender_key_is_rejected_after_decryption(self):
        packet = self._packet("A revoked identity must not enter quarantine.")
        key_id = self.receiver_signing_keys._load()["keys"][0]["key_id"]
        self.receiver_signing_keys.revoke(
            self.sender_id, key_id, operator_authorized=True,
            reason="Distributed acceptance revocation test",
        )
        with self.assertRaises(HTTPError) as error:
            self._post(packet)
        self.assertEqual(error.exception.code, 403)
        self.assertEqual(self.app.list_secure_agent_messages(), [])


if __name__ == "__main__":
    unittest.main()
