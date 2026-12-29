from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Computed, Numeric
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, Json, JsonList, PrimaryId, Score, fk


class Business(Base):
    __tablename__ = "businesses"
    id: Mapped[PrimaryId]
    extraction_key: Mapped[str]
    canonical_name: Mapped[str]
    normalized_name: Mapped[str]
    business_type: Mapped[str] = mapped_column(server_default="unknown")
    website_url: Mapped[str | None]
    district: Mapped[str | None]
    state: Mapped[str | None]
    city: Mapped[str | None]
    service_categories: Mapped[JsonList] = mapped_column(server_default="[]")
    description: Mapped[str | None]
    operational_status: Mapped[str] = mapped_column(server_default="unknown")
    evidence_trust_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    partnership_fit_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    verification_status: Mapped[str] = mapped_column(server_default="unverified")
    last_verified_at: Mapped[datetime | None]
    merged_into_id: Mapped[UUID | None] = fk("businesses.id")
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[CreatedAt]


class BusinessLocation(Base):
    __tablename__ = "business_locations"
    id: Mapped[PrimaryId]
    business_id: Mapped[UUID] = fk("businesses.id")
    location_type: Mapped[str] = mapped_column(server_default="unknown")
    town: Mapped[str | None]
    district: Mapped[str | None]
    state: Mapped[str | None]
    pin_code: Mapped[str | None]
    address_key: Mapped[str | None]
    is_primary: Mapped[bool] = mapped_column(server_default="false")
    source_document_id: Mapped[UUID | None] = fk("source_documents.id")
    created_at: Mapped[CreatedAt]


class BusinessIdentifier(Base):
    __tablename__ = "business_identifiers"
    id: Mapped[PrimaryId]
    business_id: Mapped[UUID] = fk("businesses.id")
    issuer: Mapped[str]
    identifier_type: Mapped[str]
    value: Mapped[str]
    source_document_id: Mapped[UUID | None] = fk("source_documents.id")
    created_at: Mapped[CreatedAt]


class RunBusiness(Base):
    __tablename__ = "research_run_businesses"
    research_run_id: Mapped[UUID] = fk("research_runs.id", primary_key=True)
    business_id: Mapped[UUID] = fk("businesses.id", primary_key=True)
    discovered_via: Mapped[str]
    is_new: Mapped[bool] = mapped_column(server_default="true")
    area_match: Mapped[str]
    selected_for_verification: Mapped[bool] = mapped_column(server_default="false")
    selection_reason: Mapped[str | None]
    verification_result_id: Mapped[UUID | None] = fk("verification_results.id")
    evidence_checked_at: Mapped[datetime | None]
    created_at: Mapped[CreatedAt]


class DuplicateCandidate(Base):
    __tablename__ = "duplicate_candidates"
    id: Mapped[PrimaryId]
    research_run_id: Mapped[UUID] = fk("research_runs.id")
    business_a_id: Mapped[UUID] = fk("businesses.id")
    business_b_id: Mapped[UUID] = fk("businesses.id")
    name_similarity: Mapped[Score]
    rule: Mapped[str]
    signals: Mapped[Json] = mapped_column(server_default="{}")
    decision: Mapped[str] = mapped_column(server_default="pending")
    decided_by: Mapped[UUID | None] = fk("users.id")
    decided_at: Mapped[datetime | None]
    created_at: Mapped[CreatedAt]


class BusinessEvidence(Base):
    __tablename__ = "business_evidence"
    id: Mapped[PrimaryId]
    business_id: Mapped[UUID] = fk("businesses.id")
    original_business_id: Mapped[UUID]
    source_document_id: Mapped[UUID] = fk("source_documents.id")
    research_run_id: Mapped[UUID] = fk("research_runs.id")
    claim_type: Mapped[str]
    claim_value: Mapped[Json] = mapped_column(server_default="{}")
    evidence_excerpt: Mapped[str]
    excerpt_hash: Mapped[str] = mapped_column(Computed("md5(evidence_excerpt)", persisted=True))
    source_url: Mapped[str]
    evidence_status: Mapped[str]
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    source_authenticity: Mapped[str]
    authenticity_basis: Mapped[str]
    claim_grounding: Mapped[str]
    grounding_basis: Mapped[str]
    information_freshness: Mapped[str]
    evidence_date: Mapped[date | None]
    date_basis: Mapped[str] = mapped_column(server_default="none")
    retrieved_at: Mapped[datetime]
    created_at: Mapped[CreatedAt]


class VerificationResult(Base):
    __tablename__ = "verification_results"
    id: Mapped[PrimaryId]
    business_id: Mapped[UUID] = fk("businesses.id")
    research_run_id: Mapped[UUID] = fk("research_runs.id")
    scoring_version: Mapped[str]
    identity_score: Mapped[Score]
    industry_relevance_score: Mapped[Score]
    geographic_relevance_score: Mapped[Score]
    source_recency_score: Mapped[Score]
    corroboration_score: Mapped[Score]
    operational_evidence_score: Mapped[Score]
    evidence_trust_score: Mapped[Score]
    partnership_fit_score: Mapped[Score]
    trust_breakdown: Mapped[JsonList]
    fit_breakdown: Mapped[JsonList]
    verification_status: Mapped[str]
    status_reason: Mapped[str]
    verification_summary: Mapped[str | None]
    mismatches: Mapped[JsonList] = mapped_column(server_default="[]")
    missing_evidence: Mapped[JsonList] = mapped_column(server_default="[]")
    recommendation: Mapped[str | None]
    verified_at: Mapped[CreatedAt]
    created_at: Mapped[CreatedAt]


class ReviewerNote(Base):
    __tablename__ = "reviewer_notes"
    id: Mapped[PrimaryId]
    business_id: Mapped[UUID] = fk("businesses.id")
    author_id: Mapped[UUID] = fk("users.id")
    note: Mapped[str]
    created_at: Mapped[CreatedAt]
