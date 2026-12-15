"""Generation and validation of synthetic demo data."""
from __future__ import annotations

import random
import statistics
from dataclasses import dataclass
from typing import Any

STATUSES = ("new", "paid", "cancelled")
CITIES = ("Москва", "Казань", "Новосибирск", "Екатеринбург", "Самара")

@dataclass
class Dataset:
    customers: list[dict[str, Any]]
    orders: list[dict[str, Any]]


def generate(rows: int, mode: str = "validated", seed: int = 42) -> Dataset:
    """Generate linked customer/order records using a deterministic seed."""
    if rows < 1 or rows > 100_000:
        raise ValueError("Количество строк должно быть от 1 до 100000")
    if mode not in {"copy", "perturb", "validated"}:
        raise ValueError("Неизвестный режим генерации")
    rng = random.Random(seed)
    customer_count = max(1, min(rows, max(10, rows // 3)))
    base_customers = [
        {"customer_id": i + 1, "age": 18 + (i * 7) % 63, "city": CITIES[i % len(CITIES)]}
        for i in range(customer_count)
    ]
    customers = []
    for i in range(customer_count):
        sample = dict(base_customers[i % len(base_customers)])
        sample["customer_id"] = i + 1
        if mode != "copy":
            sample["age"] = max(18, min(100, sample["age"] + rng.randint(-3, 3)))
            sample["city"] = rng.choice(CITIES) if rng.random() < .08 else sample["city"]
        customers.append(sample)
    orders = []
    for i in range(rows):
        sample_no = i % len(base_customers)
        raw_amount = 250 + (sample_no * 137) % 9000
        amount = float(raw_amount)
        if mode != "copy":
            amount *= rng.uniform(.9, 1.1)
        amount = round(amount, 2)
        status = STATUSES[(sample_no * 2) % len(STATUSES)]
        if mode != "copy" and rng.random() < .12:
            status = rng.choice(STATUSES)
        record = {"order_id": i + 1, "customer_id": rng.randint(1, customer_count), "status": status, "amount": amount}
        if mode == "validated":
            record["amount"] = max(.01, record["amount"])
            record["status"] = record["status"] if record["status"] in STATUSES else "new"
        orders.append(record)
    dataset = Dataset(customers, orders)
    if mode == "validated":
        errors = validate(dataset)
        if errors:
            raise ValueError("Сгенерированы данные с нарушениями: " + "; ".join(errors))
    return dataset


def validate(dataset: Dataset) -> list[str]:
    errors: list[str] = []
    customer_ids = [row["customer_id"] for row in dataset.customers]
    order_ids = [row["order_id"] for row in dataset.orders]
    if len(customer_ids) != len(set(customer_ids)):
        errors.append("customer_id не уникален")
    if len(order_ids) != len(set(order_ids)):
        errors.append("order_id не уникален")
    known = set(customer_ids)
    for row in dataset.customers:
        if not 18 <= row["age"] <= 100:
            errors.append(f"Возраст вне диапазона у клиента {row['customer_id']}")
    for row in dataset.orders:
        if row["customer_id"] not in known:
            errors.append(f"Неизвестный customer_id у заказа {row['order_id']}")
        if row["status"] not in STATUSES:
            errors.append(f"Недопустимый статус у заказа {row['order_id']}")
        if row["amount"] <= 0:
            errors.append(f"Сумма должна быть положительной у заказа {row['order_id']}")
    return errors


def metrics(dataset: Dataset) -> dict[str, Any]:
    ages = [r["age"] for r in dataset.customers]
    amounts = [r["amount"] for r in dataset.orders]
    status_counts = {status: sum(r["status"] == status for r in dataset.orders) for status in STATUSES}
    return {
        "customers": len(ages), "orders": len(amounts),
        "age_mean": round(statistics.mean(ages), 2),
        "age_median": round(statistics.median(ages), 2),
        "age_stdev": round(statistics.stdev(ages), 2) if len(ages) > 1 else 0,
        "amount_mean": round(statistics.mean(amounts), 2),
        "amount_median": round(statistics.median(amounts), 2),
        "amount_stdev": round(statistics.stdev(amounts), 2) if len(amounts) > 1 else 0,
        "status_share": {key: round(value / len(amounts), 4) for key, value in status_counts.items()},
        "validation_errors": len(validate(dataset)),
    }
