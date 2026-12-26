# -*- coding: utf-8 -*-
from datetime import date, datetime
from unittest.mock import patch

import pytz

from odoo.tests import TransactionCase, tagged

TODAY = 'odoo.addons.vn_hr_payroll.models.payslip_schedule.PayslipSchedule._vn_today'


@tagged('post_install', '-at_install')
class TestPayslipSchedule(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Schedule = cls.env['vn.payslip.schedule']
        cls.Payslip = cls.env['vn.payslip']
        cls.emp = cls.env['hr.employee'].create({'name': 'NV A'})
        cls.env['hr.contract'].create({
            'name': 'A', 'employee_id': cls.emp.id, 'wage': 10000000,
            'date_start': date(2026, 1, 1), 'state': 'open'})
        # its payslip fails to compute (see the test)
        cls.bad = cls.env['hr.employee'].create({'name': 'NV B'})
        cls.env['hr.contract'].create({
            'name': 'B', 'employee_id': cls.bad.id, 'wage': 1000000,
            'date_start': date(2026, 1, 1), 'state': 'open'})

    def _schedule(self, day=5, period='previous_month', employees=None):
        with patch(TODAY, return_value=date(2026, 12, 1)):
            schedule = self.Schedule.create({
                'name': 'Monthly', 'day_of_month': day, 'payslip_period_type': period,
                'employee_ids': [(6, 0, (employees or self.emp).ids)]})
            schedule.flush_recordset()  # next generation date computed on 1/12
            return schedule

    def _periods(self, employee):
        return self.Payslip.search([('employee_id', '=', employee.id)]).mapped(
            lambda p: (p.date_from, p.date_to))

    def test_generate_now_follows_period_and_does_not_move_the_job(self):
        schedule = self._schedule()
        self.assertEqual(schedule.next_generation_date, date(2026, 12, 5))
        with patch(TODAY, return_value=date(2026, 12, 3)):
            schedule.action_generate_payslips()
        # previous month, as the schedule says
        self.assertEqual(self._periods(self.emp), [(date(2026, 11, 1), date(2026, 11, 30))])
        # the job still runs on 5/12
        self.assertFalse(schedule.last_generated_date)
        self.assertEqual(schedule.next_generation_date, date(2026, 12, 5))

        # 5/12: the job runs, finds November done, moves on to 5/1
        with patch(TODAY, return_value=date(2026, 12, 5)):
            self.Schedule.cron_generate_payslips()
        self.assertEqual(len(self._periods(self.emp)), 1)
        self.assertEqual(schedule.last_generated_date, date(2026, 12, 5))
        self.assertEqual(schedule.next_generation_date, date(2027, 1, 5))

        # nothing to do before 5/1, December on 5/1
        with patch(TODAY, return_value=date(2026, 12, 20)):
            self.Schedule.cron_generate_payslips()
        self.assertEqual(len(self._periods(self.emp)), 1)
        with patch(TODAY, return_value=date(2027, 1, 5)):
            self.Schedule.cron_generate_payslips()
        self.assertIn((date(2026, 12, 1), date(2026, 12, 31)), self._periods(self.emp))

    def test_current_month(self):
        schedule = self._schedule(day=25, period='current_month')
        with patch(TODAY, return_value=date(2026, 12, 26)):
            schedule.action_generate_payslips()
        self.assertEqual(self._periods(self.emp), [(date(2026, 12, 1), date(2026, 12, 31))])

    def test_failed_employee_leaves_nothing_and_others_go_on(self):
        schedule = self._schedule(employees=self.bad | self.emp)
        Payslip = type(self.Payslip)
        compute = Payslip.compute_sheet
        bad = self.bad

        def failing_compute(payslips):
            if payslips.employee_id == bad:
                payslips.line_ids.create({'payslip_id': payslips.id, 'name': 'x', 'code': 'X'})
                raise ValueError('boom')
            return compute(payslips)

        with patch(TODAY, return_value=date(2026, 12, 5)), \
                patch.object(Payslip, 'compute_sheet', failing_compute):
            self.Schedule.cron_generate_payslips()
        self.assertFalse(self._periods(self.bad))
        self.assertEqual(len(self._periods(self.emp)), 1)
        # tried again next month, not marked as done
        self.assertEqual(schedule.next_generation_date, date(2027, 1, 5))

    def test_day_31_in_short_month(self):
        schedule = self._schedule(day=31)
        self.assertEqual(schedule.next_generation_date, date(2026, 12, 31))
        with patch(TODAY, return_value=date(2027, 1, 31)):
            schedule.action_generate_payslips(manual=False)
        self.assertEqual(schedule.next_generation_date, date(2027, 2, 28))

    def test_today_is_viet_nam_date(self):
        # 20:00 UTC on 30/11 is already 1/12 in Viet Nam
        fake_now = datetime(2026, 11, 30, 20, 0, tzinfo=pytz.utc)
        with patch('odoo.addons.vn_hr_payroll.models.payslip_schedule.datetime') as dt:
            dt.now.return_value = fake_now
            self.assertEqual(self.Schedule._vn_today(), date(2026, 12, 1))

    def test_cron_runs_at_1am_viet_nam(self):
        self.Schedule._schedule_cron()
        cron = self.env.ref('vn_hr_payroll.ir_cron_payslip_schedule_generate')
        local = pytz.utc.localize(cron.nextcall).astimezone(pytz.timezone('Asia/Ho_Chi_Minh'))
        self.assertEqual((local.hour, local.minute), (1, 0))
