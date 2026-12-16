"""One-shot, read-only schema inspection. Never print provider values."""

from .freelancehunt import Bid, Freelancer, InvalidResponse, parse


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
    try:
        bids = parse(list[Bid], raw_bids)
        rows = [bid.row(profile.id) for bid in bids]
        result["my_bids"].update(
            parse_ok=True,
            usable_own_bid_count=sum(row is not None for row in rows),
            skipped_count=sum(row is None for row in rows),
        )
    except InvalidResponse:
        result["my_bids"]["parse_ok"] = False
    return result
