"""Simulated HR / payroll system.

Pretend this is a system such as Workday or SAP SuccessFactors. Like a
real system of record, it returns full records, including sensitive
fields (bank account, PAN). Our platform will sit in front of it and
enforce role-based access and masking before anything reaches a user
or the LLM.

All employees and figures are synthetic.
"""

from fastapi import APIRouter, Depends, HTTPException, Path, status

from .data_store import EnterpriseDataStore, get_store
from .models import Employee, PayrollRecord, SalaryStructure

router = APIRouter(prefix="/mock/hr", tags=["Mock HR & Payroll"])

MonthParam = Path(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="Month as YYYY-MM", examples=["2025-12"])


def _not_found(kind: str, key: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{kind} '{key}' not found")


@router.get("/employees/{employee_id}", response_model=Employee)
def get_employee(employee_id: str, store: EnterpriseDataStore = Depends(get_store)) -> Employee:
    employee = store.employees.get(employee_id)
    if employee is None:
        raise _not_found("Employee", employee_id)
    return employee


@router.get("/employees/{employee_id}/payroll", response_model=list[PayrollRecord])
def list_payroll(
    employee_id: str, store: EnterpriseDataStore = Depends(get_store)
) -> list[PayrollRecord]:
    """Every payroll record for one employee, newest month first."""
    if employee_id not in store.employees:
        raise _not_found("Employee", employee_id)
    records = [r for (emp, _), r in store.payroll.items() if emp == employee_id]
    return sorted(records, key=lambda r: r.month, reverse=True)


@router.get("/employees/{employee_id}/payroll/{month}", response_model=PayrollRecord)
def get_payroll_record(
    employee_id: str,
    month: str = MonthParam,
    store: EnterpriseDataStore = Depends(get_store),
) -> PayrollRecord:
    if employee_id not in store.employees:
        raise _not_found("Employee", employee_id)
    record = store.payroll.get((employee_id, month))
    if record is None:
        raise _not_found("Payroll record", f"{employee_id} {month}")
    return record


@router.get("/salary-structures/{grade}", response_model=SalaryStructure)
def get_salary_structure(
    grade: str, store: EnterpriseDataStore = Depends(get_store)
) -> SalaryStructure:
    structure = store.salary_structures.get(grade)
    if structure is None:
        raise _not_found("Salary structure", grade)
    return structure
