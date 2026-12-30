#include "loan.hpp"

bool can_renew(const Loan& loan, int waiting) {
    return waiting == 0 && loan.days < shelf_cap(loan);
}

int lending_days(const Loan& request, int requested) {
    int cap = shelf_cap(request);
    if (requested < 1) return 1;
    return requested > cap ? cap : requested;
}

int renewal_quote(const Loan& loan, int extra_days) {
    if (!can_renew(loan, 0) || extra_days <= 0) return -1;
    int extra = lending_days(loan, loan.days + extra_days) - loan.days;
    return extra > 0 ? extra * daily_fee(loan) : -1;
}

Receipt lend_copy(const Loan& request, int days) {
    int due = lending_days(request, days);
    return {request.id, due * daily_fee(request), due};
}

Receipt return_loan(const Loan& loan, int days_late) {
    int late = days_late > 0 ? days_late : 0;
    return {loan.id, accrued_fee(loan, late), 0};
}

int lost_copy_fee(const Loan& loan) {
    return 12 * loan.daily_cents + (loan.member ? 500 : 1500);
}
