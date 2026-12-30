#include <cmath>
#include <string>

double seat_rate(const std::string& tier) {
    if (tier == "premium") return 18.0;
    if (tier == "balcony") return 9.0;
    return 12.0;
}

double member_rate(const std::string& level) {
    if (level == "gold") return 0.85;
    if (level == "silver") return 0.93;
    return 1.0;
}

double group_rate(int tickets) {
    if (tickets >= 20) return 0.82;
    if (tickets >= 10) return 0.9;
    return 1.0;
}

double round_cents(double amount) {
    return std::round(amount * 100.0) / 100.0;
}

double tier_subtotal(const std::string& tier, int tickets) {
    return tickets > 0 ? seat_rate(tier) * tickets : 0.0;
}

double box_office_total(const std::string& tier, int tickets, const std::string& level) {
    double subtotal = tier_subtotal(tier, tickets);
    subtotal = round_cents(subtotal * group_rate(tickets));
    return round_cents(subtotal * member_rate(level));
}

double advance_total(const std::string& tier, int tickets, const std::string& level) {
    return tickets > 0 ? round_cents(box_office_total(tier, tickets, level) + 2.5) : 0.0;
}

double group_quote(const std::string& tier, int tickets) {
    return box_office_total(tier, tickets, "none");
}

double refund_credit(double paid, int tickets, int canceled) {
    if (tickets <= 0 || canceled <= 0) return 0.0;
    const int refunded = canceled > tickets ? tickets : canceled;
    return round_cents(paid * refunded / tickets);
}

double matinee_total(const std::string& tier, int tickets) {
    const double rate = tier == "premium" ? 14.0 : tier == "balcony" ? 7.0 : 9.5;
    return tickets > 0 ? rate * tickets * 0.8 : 0.0;
}
