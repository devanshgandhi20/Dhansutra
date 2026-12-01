"""Synthetic, pure PH2.6 resolver tests. No app configuration or network."""
import random
import unittest
from decimal import Decimal as D
from modules.finance.budget_policy import Policy, month_index, resolve_policy, ZERO


def p(month, amount='5000', enabled=True, rollover=False, id=1):
    return Policy(id, month, D(amount), enabled, rollover)


def s(month):
    return month_index(month)


class BudgetPolicyTests(unittest.TestCase):
    def test_legacy_exact_and_gap(self):
        events = [p('2026-08'), p('2026-10','6000',id=2)]
        self.assertIsNone(resolve_policy(events, {}, '2026-11', '2026-09'))
        self.assertEqual(resolve_policy(events, {}, '2026-11', '2026-08').base,D('5000'))
        self.assertEqual(resolve_policy(events, {}, '2026-11', '2026-12').base,D('6000'))

    def test_year_boundary_no_carry_default(self):
        a = resolve_policy([p('2026-12')],{s('2026-12'):D('2000')},'2026-11','2027-01')
        self.assertEqual((a.base,a.carry,a.source.month),(D('5000'),ZERO,'2026-12'))

    def test_no_previous_policy(self):
        self.assertIsNone(resolve_policy([p('2027-02')], {}, '2026-11','2027-01'))

    def test_positive_carry(self):
        a=resolve_policy([p('2026-11',rollover=True)],{s('2026-11'):D('4000'),s('2026-12'):D('4500')},'2026-11','2027-01')
        self.assertEqual((a.base,a.carry,a.effective),(D('5000'),D('1500'),D('6500')))

    def test_overspend_resets(self):
        a=resolve_policy([p('2026-11',rollover=True)],{s('2026-11'):D('7000')},'2026-11','2026-12')
        self.assertEqual(a.carry,ZERO)

    def test_disabled_and_reenabled(self):
        events=[p('2026-11',rollover=True),p('2026-12',enabled=False,id=2),p('2027-02','3000',rollover=True,id=3)]
        self.assertEqual(resolve_policy(events,{},'2026-11','2027-01').effective,ZERO)
        self.assertEqual(resolve_policy(events,{},'2026-11','2027-02').carry,ZERO)
        self.assertEqual(resolve_policy(events,{},'2026-11','2027-03').effective,D('6000'))

    def test_rollover_off_on_reset(self):
        events=[p('2026-11',rollover=True),p('2026-12',id=2),p('2027-01',rollover=True,id=3)]
        self.assertEqual(resolve_policy(events,{},'2026-11','2027-01').effective,D('5000'))

    def test_base_override_keeps_positive_carry(self):
        events=[p('2026-11',rollover=True),p('2026-12','6000',rollover=True,id=2)]
        self.assertEqual(resolve_policy(events,{s('2026-11'):D('4500')},'2026-11','2026-12').effective,D('6500'))
        self.assertEqual(resolve_policy(events,{},'2026-11','2026-11').base,D('5000'))

    def test_backdated_correction_precision(self):
        events=[p('2026-11','100.05',rollover=True)]
        before=resolve_policy(events,{s('2026-11'):D('99.99')},'2026-11','2026-12')
        after=resolve_policy(events,{s('2026-11'):D('99.97')},'2026-11','2026-12')
        self.assertEqual((before.carry,after.carry),(D('0.06'),D('0.08')))
        self.assertEqual(before.base,after.base)

    def test_activation_does_not_import_legacy_carry(self):
        a=resolve_policy([p('2026-08')],{},'2026-11','2026-11')
        self.assertEqual(a.carry,ZERO)

    def test_empty_months_and_scheduled_override(self):
        events=[p('2026-11','100',rollover=True),p('2027-03','50',rollover=True,id=2)]
        self.assertEqual(resolve_policy(events,{},'2026-11','2027-03').effective,D('450'))

    def test_bad_month_and_invalid_stored_policies(self):
        for bad in ('0000-01','2026-00','2026-13','2026-1','abcd-01','２０２６-01'):
            with self.subTest(bad=bad), self.assertRaises(ValueError): s(bad)
        for events in ([p('2026-11','0')],[p('2026-11','NaN')],[p('2026-11'),p('2026-11',id=2)], [p('2026-11',enabled=False,rollover=True)]):
            with self.assertRaises(ValueError): resolve_policy(events,{},'2026-11','2026-12')

    def test_sparse_algorithm_matches_month_by_month_reference(self):
        rng=random.Random(26)
        months=[f'{2026+i//12:04}-{i%12+1:02}' for i in range(36)]
        for _ in range(150):
            events=[]; spending={}
            for i, m in enumerate(months):
                if rng.random()<0.2:
                    enabled=rng.choice([True,False]); events.append(p(m,str(rng.randrange(1,100)),enabled,enabled and rng.choice([True,False]),i+1))
                if rng.random()<0.5: spending[s(m)]=D(rng.randrange(0,200))
            active=None; carry=ZERO; lookup={e.month:e for e in events}
            for m in months:
                active=lookup.get(m,active)
                if not active or not active.enabled or not active.rollover: carry=ZERO
                got=resolve_policy(events,spending,months[0],m)
                self.assertEqual(None if got is None else (got.source,got.carry), None if active is None else (active,carry))
                if active and active.enabled and active.rollover: carry=max(ZERO,carry+active.base-spending.get(s(m),ZERO))


if __name__ == '__main__': unittest.main()
