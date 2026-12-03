"""Stage 2: Record transformation supporting v1 and v2."""
def transform_record(record):
    data = dict(record.data)
    # v2 has nested user object: {"user": {"email": ...}, "transaction": {"amount": ...}}
    if record.version == 2:
        user = data.get("user", {})
        tx = data.get("transaction", {})
        email = user.get("email", "")
        amount = tx.get("amount", 0)
        data["amount_cents"] = int(amount * 100)
        if "@" in email:
            data["masked_email"] = email[0] + "***@" + email.split("@")[1]
        else:
            data["masked_email"] = "invalid"
    else:
        # v1 flat schema
        data["amount_cents"] = int(data.get("amount", 0) * 100)
        email = data.get("email", "")
        if "@" in email:
            data["masked_email"] = email[0] + "***@" + email.split("@")[1]
        else:
            data["masked_email"] = "invalid"

    record.data = data
    return record
