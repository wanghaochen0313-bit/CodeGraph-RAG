#pragma once

#include <string>

struct Loan {
    std::string id;
    int days;
    int daily_cents;
    bool member;
};

struct Receipt {
    std::string id;
    int charge_cents;
    int due_days;
};

int daily_fee(const Loan& loan);
int late_fee_cents(const Loan& loan, int days_late);
int shelf_cap(const Loan& loan);
int accrued_fee(const Loan& loan, int days_late);
bool can_renew(const Loan& loan, int waiting);
int renewal_quote(const Loan& loan, int extra_days);
int lending_days(const Loan& request, int requested);
Receipt lend_copy(const Loan& request, int days);
Receipt return_loan(const Loan& loan, int days_late);
int lost_copy_fee(const Loan& loan);
