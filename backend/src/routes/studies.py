from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from src.cache import write_allowed
from src.enums import Role, StudyState
from src.errors import Problem
from src.models import selection as studies
from src.schemas.selection import StudyCollectInput, StudyDetail, StudyItem, StudySealInput
from src.security import require_any


router = APIRouter(prefix="/threshold-studies", tags=["Threshold studies"])


def _writable(user, action, limit):
    if not write_allowed(f"{action}:{user['id']}", limit):
        raise Problem(429, "study_limited", "Too many threshold-study requests this minute.")


@router.post("", response_model=StudyItem, status_code=201)
def seal_study(
    data: StudySealInput,
    key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=96)] = None,
    user=Depends(require_any(Role.ANALYST, Role.REVIEWER)),
):
    _writable(user, "study-seal", 20)
    item, _created = studies.seal(data, user["id"], key)
    return item


@router.get("", response_model=list[StudyItem])
def list_studies(
    state: StudyState | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(require_any(Role.ANALYST, Role.REVIEWER, Role.READER)),
):
    return studies.list_studies(state.value if state else None, limit, offset)


@router.get("/current")
def current(_user=Depends(require_any(Role.ANALYST, Role.REVIEWER, Role.READER))):
    return studies.current_value()


@router.get("/{study_id}", response_model=StudyDetail)
def detail(study_id: UUID, _user=Depends(require_any(Role.ANALYST, Role.REVIEWER, Role.READER))):
    return studies.detail(study_id)


@router.post("/{study_id}/collect", response_model=StudyItem)
def collect(
    study_id: UUID,
    data: StudyCollectInput,
    user=Depends(require_any(Role.ANALYST, Role.REVIEWER)),
):
    _writable(user, "study-collect", 20)
    item, _state = studies.collect(study_id, data.dataset_ids, user["id"], data.blind_venues)
    return item


@router.post("/{study_id}/reveal", response_model=StudyDetail)
def reveal_study(
    study_id: UUID,
    user=Depends(require_any(Role.ANALYST, Role.REVIEWER)),
):
    _writable(user, "study-reveal", 10)
    item, _revealed = studies.reveal(study_id, user["id"])
    return item
