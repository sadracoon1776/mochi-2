"""Demand-driven advisory ranking never removes complete independent verifiers."""
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from mochi.application import MochiApplication
from mochi_model import offline_reasoning as solver, pattern_interpretation as motif
from mochi_model.model import pathway_routing as route
from run import build_runtime


class LazyRouteActivationTests(unittest.TestCase):
    def test_every_direct_verifier_runs_without_unneeded_rank(self):
        names=('_ordering','_containment','_counting','_sequence','_state','_deduce',
               '_universal_subsets','_literal','_ownership','_constraints','_propositional',
               '_requirement_match','_quantity_change','_functional_match','_weekday_offset')
        visits=[]
        def traced(name,fn):
            def wrapper(question):
                visits.append(name)
                return fn(question)
            wrapper.__name__=name
            return wrapper
        preferred=Mock(side_effect=AssertionError('single proof does not need feedback rank'))
        with ExitStack() as stack:
            for name in names:
                stack.enter_context(patch.object(solver,name,traced(name,getattr(solver,name))))
            stack.enter_context(patch.object(route,'suggest',side_effect=AssertionError('single proof does not need neural rank')))
            result=solver.solve('We have 27 bronze discs and 8 violet discs. How many discs?',preferred)
        self.assertEqual(result.answer,'35')
        self.assertCountEqual(visits,names)
        preferred.assert_not_called()

    def test_preferred_evidence_order_is_retained_even_on_disagreement(self):
        first=solver.Deduction('count','supported','8',('premise A',))
        second=solver.Deduction('sequence','supported','9',('premise B',))
        def _counting(question):
            return first
        def _sequence(question):
            return second
        preferred=Mock(return_value=('_sequence',))
        with patch.object(solver,'_counting',_counting), patch.object(solver,'_sequence',_sequence), patch.object(route,'suggest',return_value='counting') as hint:
            result=solver.solve('A fresh bounded competition?',preferred)
        self.assertEqual((result.operation,result.status,result.answer,result.evidence),('path_disagreement','insufficient','',('premise B','premise A')))
        preferred.assert_called_once_with()
        hint.assert_called_once()

    def test_rank_can_choose_provenance_between_agreeing_verifiers_only(self):
        first=solver.Deduction('count','supported','12',('independent A',))
        second=solver.Deduction('sequence','supported','12',('independent B',))
        def _counting(question):return first
        def _sequence(question):return second
        with patch.object(solver,'_counting',_counting),patch.object(solver,'_sequence',_sequence),patch.object(route,'suggest',return_value='counting'):
            self.assertEqual(solver.solve('A fresh agreeing competition?'),first)
            self.assertEqual(solver.solve('A fresh agreeing competition?',lambda:('_sequence',)),second)

    def test_context_and_motif_checks_all_run_and_only_order_multiple_candidates(self):
        one=solver.Deduction('context_state','supported','yes',('stated A',))
        two=solver.Deduction('context_membership','insufficient','',('stated B',))
        def _context_state(parts):return one
        def _context_membership(parts):return two
        preferred=Mock(return_value=('_context_membership',))
        with patch.object(solver,'_context_state',_context_state),patch.object(solver,'_context_membership',_context_membership):
            self.assertEqual(solver._contextual_paths('Synthetic premise. Synthetic query?',preferred),[two,one])
        preferred.assert_called_once_with()
        a=motif.Proposal('motif_containment','A canonical clause?',())
        b=motif.Proposal('motif_comparison','B canonical clause?',())
        preferred=Mock(return_value=('motif_comparison',))
        with patch.object(motif,'_location',return_value=a) as loc,patch.object(motif,'_comparison',return_value=None) as cmp,patch.object(motif,'_analogy',return_value=None) as analogy,patch.object(motif,'sequence_hint',side_effect=AssertionError('one complete motif needs no HMM')):
            self.assertEqual([p.route for p in motif.proposals('Independent premise. Independent query?',preferred)],['motif_containment'])
            loc.assert_called_once();cmp.assert_called_once();analogy.assert_called_once()
        preferred.assert_not_called()
        with patch.object(motif,'_location',return_value=a) as loc,patch.object(motif,'_comparison',return_value=b) as cmp,patch.object(motif,'_analogy',return_value=None) as analogy,patch.object(motif,'sequence_hint',return_value={'labels':['location','question']}) as hint:
            proposals=motif.proposals('Independent premise. Independent query?',preferred)
            self.assertEqual([p.route for p in proposals],['motif_comparison','motif_containment'])
            loc.assert_called_once();cmp.assert_called_once();analogy.assert_called_once();hint.assert_called_once()
        preferred.assert_called_once_with()

    def test_lazy_snapshot_refreshes_next_turn_without_prompt_or_reward_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=MochiApplication(build_runtime(Path(tmp)))
            with patch.object(route,'preferred_routes',side_effect=[('_sequence',),('_ordering',)]) as read:
                first=route.turn_route_order(app,'mochi-local')
                read.assert_not_called()
                self.assertEqual(route.resolve_order(first),('_sequence',))
                self.assertEqual(route.resolve_order(first),('_sequence',))
                self.assertEqual(read.call_count,1)
                second=route.turn_route_order(app,'mochi-local')
                self.assertEqual(read.call_count,1)
                self.assertEqual(route.resolve_order(second),('_ordering',))
                self.assertEqual(read.call_count,2)
            self.assertFalse(route._feedback_path(app).exists())
            self.assertFalse(route._reward_path(app).exists())


if __name__=='__main__':unittest.main()
