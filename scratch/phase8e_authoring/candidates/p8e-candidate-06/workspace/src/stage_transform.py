"""Stage 2: Record transformation."""
def transform_record(record):
    # Bug: assumes flat v1 payload only; crashes on v2 nested structures
    data = dict(record.data)
    data["amount_cents"] = int(data["amount"] * 100)
    data["masked_email"] = data["email"][0] + "***@" + data["email"].split("@")[1]
    record.data = data
    return record
