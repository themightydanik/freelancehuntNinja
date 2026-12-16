"""One-shot, read-only schema inspection. Never print provider values."""

import re

from pydantic import TypeAdapter, ValidationError

from .freelancehunt import Bid, BidFields, Freelancer, InvalidResponse, Money, parse


def shape(value, depth=3):
    """Describe field names and JSON types only; never include field values."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return {
            "kind": "array",
            "count": len(value),
            "item": shape(value[0], depth - 1) if value and depth > 0 else None,
        }
    if isinstance(value, dict):
        result = {"kind": "object", "keys": sorted(str(key) for key in value)}
        if depth > 0:
            result["fields"] = {
                str(key): shape(item, depth - 1)
                for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
            }
        return result
    return type(value).__name__


def inspect_api(api):
    """Read /my/profile and the first /my/bids page; return sanitized metadata."""
    profile_doc = api.get("/my/profile")
    profile_data = profile_doc.get("data") if isinstance(profile_doc, dict) else None
    result = {"profile": {"shape": shape(profile_data)}}
    try:
        profile = parse(Freelancer, profile_data)
    except InvalidResponse:
        result["profile"]["parse_ok"] = False
        result["my_bids"] = {"checked": False, "reason": "profile_shape_invalid"}
        return result

    result["profile"]["parse_ok"] = True
    bids_doc = api.get("/my/bids", {"page[number]": 1})
    raw_bids = bids_doc.get("data") if isinstance(bids_doc, dict) else None
    links = bids_doc.get("links") if isinstance(bids_doc, dict) else None
    result["my_bids"] = {
        "page_count": len(raw_bids) if isinstance(raw_bids, list) else None,
        "item_shape": shape(raw_bids[0]) if isinstance(raw_bids, list) and raw_bids else None,
        "links_keys": sorted(links) if isinstance(links, dict) else None,
        "self_type": shape(links.get("self")) if isinstance(links, dict) else None,
        "next_state": (
            "absent" if isinstance(links, dict) and "next" not in links
            else "null" if isinstance(links, dict) and links.get("next") is None
            else shape(links.get("next")) if isinstance(links, dict)
            else "invalid"
        ),
    }
    if not isinstance(raw_bids, list):
        result["my_bids"].update(parse_ok=False, invalid_response_shape=True)
        return result

    invalid_fields = {}
    budget_validation_failures = {}
    budget_currency_counts = {}
    type_matches = {
        "bid": 0,
        "project": 0,
        "freelancer": 0,
    }
    parsed_count = 0
    skipped_count = 0
    for item in raw_bids:
        if not isinstance(item, dict):
            invalid_fields["resource"] = invalid_fields.get("resource", 0) + 1
            continue
        if item.get("type") == "bid":
            type_matches["bid"] += 1
        attrs = item.get("attributes")
        if not isinstance(attrs, dict):
            invalid_fields["attributes"] = invalid_fields.get("attributes", 0) + 1
            continue
        for name, field in BidFields.model_fields.items():
            if name not in attrs:
                continue
            try:
                TypeAdapter(field.annotation).validate_python(attrs[name])
            except ValidationError:
                invalid_fields[name] = invalid_fields.get(name, 0) + 1
        if "budget" in attrs:
            budget = attrs["budget"]
            currency = budget.get("currency") if isinstance(budget, dict) else None
            currency_key = currency if isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency) else "<invalid-or-missing>"
            budget_currency_counts[currency_key] = budget_currency_counts.get(currency_key, 0) + 1
            try:
                TypeAdapter(Money).validate_python(attrs["budget"])
            except ValidationError as exc:
                for error in exc.errors(include_input=False):
                    key = ".".join(str(part) for part in error["loc"])
                    key = f"{key}:{error['type']}"
                    budget_validation_failures[key] = (
                        budget_validation_failures.get(key, 0) + 1
                    )
        project = attrs.get("project")
        if isinstance(project, dict) and project.get("type") == "project":
            type_matches["project"] += 1
        freelancer = attrs.get("freelancer")
        if isinstance(freelancer, dict) and freelancer.get("type") == "freelancer":
            type_matches["freelancer"] += 1
        try:
            bid = parse(Bid, item)
            row = bid.row(profile.id)
            parsed_count += 1
            skipped_count += row is None
        except InvalidResponse:
            continue

    result["my_bids"].update(
        parse_ok=parsed_count == len(raw_bids),
        parsed_record_count=parsed_count,
        failed_record_count=len(raw_bids) - parsed_count,
        usable_own_bid_count=parsed_count - skipped_count,
        skipped_count=skipped_count,
        invalid_field_counts=invalid_fields,
        budget_validation_failures=budget_validation_failures,
        budget_currency_counts=budget_currency_counts,
        expected_resource_type_match_counts=type_matches,
    )
    return result
