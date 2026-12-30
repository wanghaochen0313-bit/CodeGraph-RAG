#include "loan.hpp"

int daily_fee(const Loan& loan) {
    return loan.daily_cents + (loan.member ? 0 : 25);
}

int late_fee_cents(const Loan& loan, int days_late) {
    return days_late > 0 ? days_late * daily_fee(loan) : 0;
}

int shelf_cap(const Loan& loan) {
    return loan.member ? 21 : 14;
}

int accrued_fee(const Loan& loan, int days_late) {
    int fee = late_fee_cents(loan, days_late);
    return fee > 0 ? fee + 50 : 0;
}
