"""Each step returns a bounded page of mutations and a JSON resume point."""

from .freelancehunt import Bid, Client, Missing, Project


def step(api: Client, account: int, categories: list[int], cursor: dict):
    state = dict(cursor)
    phase = state.get("phase", "mine")
    page = state.get("page", 1)
    if phase == "mine":
        items, nxt = api.page("/my/bids", page, Bid)
        rows = [bid.row(account) for bid in items]
        state = (
            {"phase": "mine", "page": nxt}
            if nxt
            else {"phase": "projects", "index": 0, "page": 1}
        )
    elif phase == "projects":
        index = state["index"]
        items, nxt = api.page(
            "/projects", page, Project, categories[index] if categories else None
        )
        rows = [project.row() for project in items]
        if nxt:
            state["page"] = nxt
        elif index + 1 < len(categories):
            state.update(index=index + 1, page=1)
        else:
            state = {"phase": "done"}
        if items:
            state = {"phase": "detail", "ids": [p.id for p in items], "resume": state}
    else:
        ident = state["ids"][0]
        if phase == "detail":
            try:
                return [api.detail(ident)], {**state, "phase": "bids", "page": 1}, 0
            except Missing:
                return [], {**state, "phase": "bids", "page": 1}, 1
        if phase != "bids":
            raise ValueError("cursor")
        try:
            items, nxt = api.page(f"/projects/{ident}/bids", page, Bid)
            rows = [bid.row(account, ident) for bid in items]
        except Missing:  # unavailable project endpoint, never infer an empty bid list
            if page > 1:
                raise  # A promised continuation disappeared.
            rows, nxt = [None], None
        if nxt:
            state["page"] = nxt
        elif len(state["ids"]) > 1:
            state.update(ids=state["ids"][1:], phase="detail", page=1)
        else:
            state = state["resume"]
    return [r for r in rows if r], state, rows.count(None)
