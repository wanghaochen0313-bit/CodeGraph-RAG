# CodeGraph-RAG Query

**Issue:** Which functions set the subtotal and the remote fee?

**Method:** `hybrid` | **k:** 3 | **Budget:** 1600

## Target

### `total_price`

- **Name:** `total_price`
- **ID:** `shipping.cpp::total_price`
- **Location:** `shipping.cpp:36`

```cpp
double total_price(const Parcel& p) {
    return subtotal_price(p) + tax_amount(p);
}
```

## Ranked support

### 1. `subtotal_price`

- **Name:** `subtotal_price`
- **ID:** `shipping.cpp::subtotal_price`
- **Location:** `shipping.cpp:24`

```cpp
double subtotal_price(const Parcel& p) {
    return 5.0 + billable_weight(p) * 1.8 + remote_fee(p) + pickup_fee(p);
}
```

### 2. `tax_amount`

- **Name:** `tax_amount`
- **ID:** `shipping.cpp::tax_amount`
- **Location:** `shipping.cpp:32`

```cpp
double tax_amount(const Parcel& p) {
    return subtotal_price(p) * tax_rate(p);
}
```

### 3. `remote_fee`

- **Name:** `remote_fee`
- **ID:** `shipping.cpp::remote_fee`
- **Location:** `shipping.cpp:16`

```cpp
double remote_fee(const Parcel& p) {
    return p.remote ? 12.5 : 0.0;
}
```
