const $ = (id) => document.getElementById(id);
const SESSION_KEY = "mochi_local_session_id";
let lastExchange = "";

function apiError(data, status) {
  const value = data && data.error;
  if (value && typeof value === "object") {
    const error = new Error(typeof value.message === "string" ? value.message : "Local request failed.");
    error.code = value.code;
    error.retryable = value.retryable === true;
    return error;
  }
  return new Error(typeof value === "string" ? value : String(status));
}

async function getSessionId() {
  const stored = await chrome.storage.local.get(SESSION_KEY);
  return stored[SESSION_KEY] || null;
}

$("go").addEventListener("click", async () => {
  const prompt = $("prompt").value.trim();
  if (!prompt) {
    $("out").textContent = "Give Mochi something to think about first.";
    return;
  }
  $("go").disabled = true;
  $("remember").disabled = true;
  lastExchange = "";
  $("out").textContent = "Thinking...";
  try {
    const sessionId = await getSessionId();
    const res = await fetch("http://127.0.0.1:8000/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt, session_id: sessionId }),
    });
    const data = await res.json();
    if (!res.ok) throw apiError(data, res.status);
    if (data.session_id) {
      await chrome.storage.local.set({ [SESSION_KEY]: data.session_id });
    }
    const answer = data.text || "The local model returned an empty response.";
    $("out").textContent = answer;
    if (data.private_turn === false) {
      lastExchange = "User: " + prompt + "\nMOCHI: " + answer;
      $("remember").disabled = false;
      $("remember").textContent = "Save last exchange to memory";
    } else {
      lastExchange = "";
      $("remember").disabled = true;
      $("remember").textContent = "Private exchange not available for saving";
    }
    $("prompt").value = "";
  } catch (error) {
    $("out").textContent = ["MEMORY_WRITE_FAILED", "CONVERSATION_FORGET_FAILED"].includes(error.code) ? error.message :
      "Couldn't reach MOCHI or the request failed. Check the local window before retrying.";
  } finally {
    $("go").disabled = false;
  }
});

$("remember").addEventListener("click", async () => {
  if (!lastExchange) return;
  $("remember").disabled = true;
  $("remember").textContent = "Saving...";
  try {
    const res = await fetch("http://127.0.0.1:8000/memory", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        content: lastExchange,
        category: "conversation",
        tags: ["explicitly_saved", "browser_extension"],
      }),
    });
    const data = await res.json();
    if (!res.ok) throw apiError(data, res.status);
    $("remember").textContent = "Saved to MOCHI memory";
  } catch (error) {
    // Only a confirmed absent write may be retried blindly. If the response
    // is missing or verification failed, a copy may already exist.
    const retry = error.code === "MEMORY_WRITE_FAILED" && error.retryable === true;
    $("remember").disabled = !retry;
    $("remember").textContent = retry ? "Retry saving exchange" : "Save not confirmed";
    $("out").textContent += "\n" + (error.code === "MEMORY_WRITE_FAILED" ? error.message :
      "Save not confirmed. Check stored memory before retrying.");
  }
});
