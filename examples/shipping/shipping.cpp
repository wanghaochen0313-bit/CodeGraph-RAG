#include <algorithm>

struct Parcel {
    double kg, length, width, height, distance_km;
    bool remote, pickup;
};

double dim_weight(const Parcel& p) {
    return p.length * p.width * p.height / 5000.0;
}

double billable_weight(const Parcel& p) {
    return std::max(p.kg, dim_weight(p));
}

double remote_fee(const Parcel& p) {
    return p.remote ? 12.5 : 0.0;
}

double pickup_fee(const Parcel& p) {
    return p.pickup ? 3.0 + 0.4 * p.distance_km : 0.0;
}

double subtotal_price(const Parcel& p) {
    return 5.0 + billable_weight(p) * 1.8 + remote_fee(p) + pickup_fee(p);
}

double tax_rate(const Parcel& p) {
    return p.remote ? 0.13 : 0.08;
}

double tax_amount(const Parcel& p) {
    return subtotal_price(p) * tax_rate(p);
}

double total_price(const Parcel& p) {
    return subtotal_price(p) + tax_amount(p);
}

double express_fee() {
    return 9.5;
}

double express_total(const Parcel& p) {
    const double base = p.kg * 3.0;
    return base + express_fee() + 0.15 * base;
}
