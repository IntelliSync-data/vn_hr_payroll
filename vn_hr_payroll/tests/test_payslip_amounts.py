# -*- coding: utf-8 -*-
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPayslipAmounts(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.env['vn.payroll.config'].get_config()
        cls.config.write({'vn_personal_deduction': 11000000, 'vn_dependant_deduction': 4400000})

    def _payslip(self, wage, stype=None, payslip_vals=None, **contract_vals):
        emp = self.env['hr.employee'].create({'name': 'NV'})
        contract = self.env['hr.contract'].create(dict({
            'name': 'C', 'employee_id': emp.id, 'wage': wage, 'date_start': date(2026, 1, 1),
            'state': 'open', 'vn_structure_type_id': stype and stype.id}, **contract_vals))
        payslip = self.env['vn.payslip'].create({
            'employee_id': emp.id, 'contract_id': contract.id,
            'date_from': date(2026, 11, 1), 'date_to': date(2026, 11, 30), **(payslip_vals or {})})
        payslip.compute_sheet()
        return payslip

    def test_regular_employee(self):
        p = self._payslip(30000000)
        self.assertEqual(p.total_insurance_employee, 3150000)  # 10.5%
        self.assertEqual(p.taxable_income, 30000000 - 3150000 - 11000000)
        self.assertEqual(p.pit, 15850000 * 0.15 - 750000)
        self.assertEqual(p.net_income, 30000000 - 3150000 - p.pit)

    def test_deductions_come_from_settings(self):
        self.config.write({'vn_personal_deduction': 15500000, 'vn_dependant_deduction': 6200000})
        p = self._payslip(30000000, vn_number_of_dependants=1)
        self.assertEqual(p.contract_id.vn_personal_deduction, 15500000)
        self.assertEqual(p.contract_id.vn_total_deduction, 15500000 + 6200000)
        self.assertEqual(p.taxable_income, 30000000 - 3150000 - 15500000 - 6200000)

    def test_second_job_pays_no_insurance(self):
        stype = self.env.ref('vn_hr_payroll.vnpayroll_structure_type_second_job')
        p = self._payslip(10000000, stype)
        self.assertEqual(p.total_insurance_employee, 0)
        self.assertEqual(p.total_insurance_company, 0)

    def test_freelancer_by_code_not_name(self):
        stype = self.env.ref('vn_hr_payroll.vnpayroll_structure_type_freelancer')
        stype.name = 'Cộng tác viên'
        p = self._payslip(200000, stype, payslip_vals={'worked_hours': 10})
        self.assertTrue(p.is_freelancer)
        self.assertTrue(p.is_hourly)
        self.assertEqual(p.total_insurance_employee, 0)

    def test_negative_net_is_noted_not_blocking(self):
        p = self._payslip(1000000, vn_union_fee=9000000)
        self.assertLess(p.net_income, 0)
        self.assertTrue(p.line_ids.filtered(lambda line: line.code == 'NET'))
        self.assertIn('Net income is negative', p.message_ids[:1].body)
        with self.assertRaises(UserError):
            p.action_payslip_done()
