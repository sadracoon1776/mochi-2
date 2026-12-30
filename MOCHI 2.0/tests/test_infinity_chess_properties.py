"""Independent finite oracle for Infinity Chess graph support and conflict isolation.

The oracle enumerates root subsets instead of propagating support bases. No
training, persistent state, native checkpoint, external input or network.
"""
import itertools
import random
import unittest

from mochi.knowledge_confidence import ReviewedPremise, Justification, reason_snapshot


def closure(roots, rules, blocked=()):
    result = set(roots) - set(blocked)
    while True:
        updated = result | {r.conclusion for r in rules
                            if r.conclusion not in blocked and set(r.requires) <= result}
        if updated == result:
            return result
        result = updated


def oracle(roots, rules, exclusions):
    initial = closure((r[2] for r in roots), rules)
    blocked = {node for pair in exclusions if set(pair) <= initial for node in pair}
    bases = {}
    for n in range(1, len(roots) + 1):
        for subset in itertools.combinations(roots, n):
            basis = frozenset(subset)
            for node in closure((r[2] for r in subset), rules, blocked):
                paths = bases.setdefault(node, [])
                if not any(old <= basis for old in paths):
                    paths.append(basis)
    return {node: tuple(sorted(tuple(sorted(b)) for b in paths))
            for node, paths in bases.items()}, tuple(sorted(blocked))


def exercise(seed, count):
    rng = random.Random(seed)
    nodes = tuple("abcdefghi")
    stats = {"graphs": count, "full": 0, "focused": 0, "budget": 0}
    for i in range(count):
        scope = "case-" + str(i)
        premises = tuple(ReviewedPremise(scope, rng.choice(nodes), "source-"+str(j),
                                         rng.choice(("old","new")), rng.choice((True,True,False)))
                         for j in range(rng.randint(1,6)))
        revisions = {p.origin: rng.choice(("old","new", "missing")) for p in premises}
        rules = tuple(Justification(scope, rng.choice(nodes), tuple(rng.sample(nodes, rng.randint(1,3))))
                      for _ in range(rng.randint(1,12)))
        exclusions = tuple(tuple(rng.sample(nodes,2)) for _ in range(rng.randint(0,3)))
        focus = (rng.choice(nodes),)
        for version in (revisions, {**revisions, premises[0].origin:premises[0].revision}):
            roots = tuple(sorted({(p.origin,p.revision,p.claim) for p in premises
                                  if p.reviewed and version[p.origin]==p.revision}))
            expected, blocked = oracle(roots,rules,exclusions)
            actual = reason_snapshot(scope,premises+premises[:1],version,rules,exclusions)
            if not actual.complete:
                stats["budget"] += 1
                assert not actual.support, (seed,i,"partial result")
                continue
            stats["full"] += 1
            assert (actual.support,actual.conflicts)==(expected,blocked), (seed,i,"full",actual,expected,blocked)
            focused = reason_snapshot(scope,tuple(reversed(premises)),version,
                                      tuple(reversed(rules)),tuple(reversed(exclusions)),focus=focus)
            if focused.complete:
                stats["focused"] += 1
                assert focused.status(focus[0])==actual.status(focus[0]), (seed,i,"focus",focus)
                assert focused.support.get(focus[0])==expected.get(focus[0]), (seed,i,"basis",focus)
            else:
                stats["budget"] += 1
                assert not focused.support, (seed,i,"partial focus")
            replay = reason_snapshot(scope,tuple(reversed(premises)),version,tuple(reversed(rules)),exclusions)
            assert replay==actual, (seed,i,"order or copy")
    return stats


class InfinityChessPropertyTests(unittest.TestCase):
    def test_random_graphs_match_independent_exhaustive_oracle(self):
        result = exercise(81019, 500)
        self.assertEqual(result, {"graphs": 500, "full": 1000, "focused": 1000, "budget": 0})
