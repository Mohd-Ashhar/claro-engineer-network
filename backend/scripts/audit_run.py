"""Check a finished run against the promises the app makes about its data.

    python -m scripts.audit_run RUN_ID

Prints one line per check and exits with an error if any fails.
"""

import argparse
import asyncio
import re
import sys
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_engine, transaction
from app.models import Campaign, LeaderboardPoint, Registration
from app.services import campaigns
from app.services.redaction import redact_text, safe_url
from app.services.registration_rules import registration_rules

# Each query returns the rows that break the promise.
CHECKS = {
    "The research finished and found businesses": """
        select status from research_runs where id = :run and purged_at is null and (
          not (status = 'completed' or (status = 'paused' and current_node = 'human_approval'))
          or not exists (select 1 from research_run_businesses where research_run_id = :run))""",
    "Every business has a source that places it in the area": """
        select b.canonical_name from research_run_businesses r join businesses b on b.id = r.business_id
        where r.research_run_id = :run and not exists (
          select 1 from business_evidence e where e.business_id = b.id and e.claim_type = 'geographic_presence'
            and e.claim_value ->> 'district' in ('Warangal', 'Hanamkonda'))""",
    "Every quote is in its source, word for word": """
        select b.canonical_name || ': ' || left(e.evidence_excerpt, 80)
        from business_evidence e join source_documents s on s.id = e.source_document_id
          join businesses b on b.id = e.business_id
        where e.research_run_id = :run
          and position(lower(regexp_replace(e.evidence_excerpt, '\\s+', ' ', 'g'))
                       in lower(regexp_replace(s.content_text, '\\s+', ' ', 'g'))) = 0""",
    "Every quote links to a web page": """
        select e.source_url from business_evidence e
        where e.research_run_id = :run and e.source_url !~ '^https?://'""",
    "No business was merged on one signal alone": """
        select d.rule from duplicate_candidates d where d.research_run_id = :run and d.decision = 'auto_merged'
          and d.rule not in ('same_registration_and_similar_name', 'same_name_and_address', 'same_name_and_domain')""",
    "Every point rests on proven evidence about that business": """
        select b.canonical_name || ': ' || (line ->> 'dimension')
        from verification_results v join businesses b on b.id = v.business_id,
          jsonb_array_elements(v.trust_breakdown || v.fit_breakdown) line
        where v.research_run_id = :run and (line ->> 'points')::int > 0 and (
          jsonb_array_length(line -> 'evidence_ids') = 0 or exists (
            select 1 from jsonb_array_elements_text(line -> 'evidence_ids') used
            where not exists (
              select 1 from business_evidence e
              where e.id = used::uuid and e.business_id = v.business_id and e.research_run_id = :run
                and e.evidence_status = 'supports' and e.claim_grounding = 'grounded')))""",
    "Every score is the sum of its parts, and a material mismatch is never overruled": """
        select b.canonical_name from verification_results v join businesses b on b.id = v.business_id
        where v.research_run_id = :run and (
          v.evidence_trust_score <> (select sum((x ->> 'points')::int) from jsonb_array_elements(v.trust_breakdown) x)
          or v.partnership_fit_score <> (select sum((x ->> 'points')::int) from jsonb_array_elements(v.fit_breakdown) x)
          or (v.verification_status <> 'needs_review'
              and v.mismatches @> cast('[{"material": true}]' as jsonb)))""",
    "Campaigns address only partially verified or better businesses that work in the area": """
        select b.canonical_name from business_segments s join business_segment_members m on m.segment_id = s.id
          join businesses b on b.id = m.business_id
        where s.research_run_id = :run and not exists (
          select 1 from verification_results v where v.research_run_id = :run and v.business_id = b.id
            and v.verification_status in ('verified', 'partially_verified')
            and v.fit_breakdown @> any (array['[{"dimension": "coverage", "band": "based_in"}]'::jsonb,
              '[{"dimension": "coverage", "band": "serves"}]'::jsonb]))""",
    "Offers stay within ₹1,000 for one engineer and ₹50,000 in all": """
        select c.campaign_name from campaigns c join campaign_offers o on o.campaign_id = c.id
        where c.research_run_id = :run group by c.id
        having sum(o.reward_per_engineer) > 1000 or sum(o.total_allocated_budget) <> c.proposed_budget
          or (select sum(proposed_budget) from campaigns where research_run_id = :run) > 50000""",
    "No campaign was approved without a reviewer's decision": """
        select c.campaign_name from campaigns c
        where c.research_run_id = :run and c.campaign_status in ('approved', 'paused', 'completed')
          and not exists (select 1 from approvals a where a.campaign_id = c.id and a.action = 'approved')""",
    "Registration is open only for campaigns that a person approved": """
        select c.campaign_name from campaigns c where c.research_run_id = :run
          and (exists (select 1 from campaign_invitations i where i.campaign_id = c.id)
               or exists (select 1 from registrations r where r.campaign_id = c.id))
          and not exists (select 1 from approvals a where a.campaign_id = c.id and a.action = 'approved')""",
    "Every recommendation shows the outcomes it rests on": """
        select left(l.recommendation, 80) from learning_recommendations l join campaigns c on c.id = l.campaign_id
        where c.research_run_id = :run and coalesce(l.supporting_metrics -> 'figures', '{}') = '{}'""",
}
# Everything a run keeps that came from outside.
STORED_TEXT = """
    select 'source' as kind, concat_ws(' ', content_text, extracted_content::text, error_message) as body
      from source_documents where research_run_id = :run
    union all select 'evidence', concat_ws(' ', evidence_excerpt, claim_value::text)
      from business_evidence where research_run_id = :run
    union all select 'log', concat_ws(' ', input_summary::text, output_summary::text, error_message)
      from agent_execution_logs where research_run_id = :run
    union all select 'campaign', concat_ws(' ', campaign_name, campaign_angle, value_proposition, rationale)
      from campaigns where research_run_id = :run
    union all select 'message', concat_ws(' ', m.subject, m.message_body, m.follow_up_body)
      from campaign_messages m join campaigns c on c.id = m.campaign_id where c.research_run_id = :run
    union all select 'decision', a.comments
      from approvals a join campaigns c on c.id = a.campaign_id
      where c.research_run_id = :run and a.comments is not null
    union all select 'outcome', e.event_metadata::text
      from campaign_events e join campaigns c on c.id = e.campaign_id where c.research_run_id = :run
    union all select 'recommendation', concat_ws(' ', l.recommendation, l.supporting_metrics::text)
      from learning_recommendations l join campaigns c on c.id = l.campaign_id where c.research_run_id = :run
    union all select 'business', concat_ws(' ', b.canonical_name, b.website_url, b.city, b.service_categories::text)
      from businesses b join research_run_businesses r on r.business_id = b.id where r.research_run_id = :run
    union all select 'verification', concat_ws(' ', verification_summary, status_reason, trust_breakdown::text,
        fit_breakdown::text, mismatches::text, missing_evidence::text, recommendation)
      from verification_results where research_run_id = :run
    union all select 'note', n.note
      from reviewer_notes n join research_run_businesses r on r.business_id = n.business_id
      where r.research_run_id = :run
    union all select 'search', concat_ws(' ', query, error_message) from search_queries where research_run_id = :run
    union all select 'plan', concat_ws(' ', search_plan::text, final_summary::text, error_message)
      from research_runs where id = :run
    union all select 'event', concat_ws(' ', payload::text, last_error)
      from workflow_outbox where research_run_id = :run
    union all select 'evaluation', concat_ws(' ', ai_output::text, human_assessment::text, evaluator_notes)
      from ai_evaluations where research_run_id = :run
    union all select 'evaluation', concat_ws(' ', worst_mistake, corrective_action)
      from evaluation_conclusions where research_run_id = :run
    union all select 'workflow state', concat_ws(' ', checkpoint -> 'channel_values', metadata)
      from langgraph.checkpoints where thread_id = cast(:run as text)
    union all select 'workflow state', encode(blob, 'escape')
      from langgraph.checkpoint_blobs where thread_id = cast(:run as text) and blob is not null
    union all select 'workflow state', encode(blob, 'escape')
      from langgraph.checkpoint_writes where thread_id = cast(:run as text)"""


# One in a hundred random record IDs has digits that look like a phone or Aadhaar number.
_RECORD_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


async def audit(session: AsyncSession, run_id: UUID) -> list[tuple[str, list[str]]]:
    run = {"run": run_id}
    results = [(name, [str(r[0]) for r in await session.execute(text(sql), run)]) for name, sql in CHECKS.items()]
    # The redactor finds more kinds of contact details than the database check does.
    dirty = [
        f"{kind}: {len(body)} characters"
        for kind, body in await session.execute(text(STORED_TEXT), run)
        if redact_text(_RECORD_ID.sub(" ", body))[1]
    ]
    urls = await session.scalars(text("select source_url from source_documents where research_run_id = :run"), run)
    dirty += [f"address of a source: {len(url)} characters" for url in urls if safe_url(url) != url]
    faults = [
        f"{campaign.campaign_name}: {problem.message}"
        for campaign in await session.scalars(
            select(Campaign).where(Campaign.research_run_id == run_id, Campaign.campaign_status != "draft")
        )
        for problem in campaigns.check_texts(await campaigns.load_content(session, campaign), ())
    ]
    # What was earned, worked out again from the registration.
    points: dict[UUID, int] = {}
    for registration_id, value in await session.execute(
        select(LeaderboardPoint.registration_id, LeaderboardPoint.points)
    ):
        points[registration_id] = points.get(registration_id, 0) + value
    wrong_points = [
        r.display_name
        for r in await session.scalars(
            select(Registration)
            .join(Campaign, Campaign.id == Registration.campaign_id)
            .where(Campaign.research_run_id == run_id)
        )
        if not r.consent_given
        or points.get(r.id, 0)
        != sum(registration_rules().points_for(solar_experience=r.solar_experience, services=len(r.services)).values())
    ]
    return [
        *results,
        ("Every registration has consent and exactly the points it earned", wrong_points),
        ("No contact details are stored", dirty),
        ("Campaigns that wait for approval promise nothing and quote the right amounts", faults),
    ]


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", type=UUID)
    run_id = parser.parse_args().run_id
    async with transaction() as session:
        results = await audit(session, run_id)
    await get_engine().dispose()
    for name, broken in results:
        print(f"{'FAIL' if broken else 'ok  '} {name}")
        for line in broken[:10]:
            print(f"       {line}")
    return 1 if any(broken for _, broken in results) else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
