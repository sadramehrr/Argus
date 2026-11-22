from datetime import UTC, datetime
from urllib.parse import quote

from backend.app.adapters.http import request

HUB = "https://hub.snapshot.org/graphql"
PROPOSALS = """
query PublicProposals($spaces: [String!], $skip: Int!, $floor: Int!) {
  proposals(first: 100, skip: $skip, where: {space_in: $spaces, end_gte: $floor},
            orderBy: "created", orderDirection: desc) {
    id title start end created state space { id }
  }
}
"""


def proposal_pages(client, space_ids, floor: datetime):
    for skip in (0, 100, 200, 300, 400):
        response = request(
            client,
            "POST",
            HUB,
            json={
                "query": PROPOSALS,
                "variables": {
                    "spaces": sorted(space_ids),
                    "skip": skip,
                    "floor": int(floor.timestamp()),
                },
            },
        ).json()
        if response.get("errors"):
            raise ValueError("Snapshot returned GraphQL errors")
        records = response["data"]["proposals"]
        if not isinstance(records, list):
            raise TypeError("Invalid Snapshot proposals list")
        yield records
        if len(records) < 100:
            break


def unix_time(value):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("Invalid Snapshot timestamp")
    return datetime.fromtimestamp(value, tz=UTC)


def proposal_fields(row, space):
    proposal_id = row["id"]
    title = row["title"]
    if not isinstance(proposal_id, str) or not proposal_id or len(proposal_id) > 255:
        raise ValueError("Invalid Snapshot proposal ID")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Invalid Snapshot proposal title")
    start, end = unix_time(row["start"]), unix_time(row["end"])
    if end < start or row["state"] not in {"active", "closed", "pending"}:
        raise ValueError("Invalid Snapshot proposal times or state")
    return {
        "type": "governance_vote",
        "title": title.strip()[:300],
        "starts_at_utc": start,
        "ends_at_utc": end,
        "source_published_at_utc": unix_time(row["created"]),
        "status": row["state"],
        "proposal_id": proposal_id,
        "governance_space": space,
        "source_url": f"https://snapshot.box/#/s:{quote(space, safe='')}/proposal/{quote(proposal_id, safe='')}",
    }
