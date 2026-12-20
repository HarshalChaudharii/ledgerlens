"""``GET /jobs/{job_id}``: poll a background job until it is succeeded, failed or interrupted."""

from fastapi import APIRouter

from ledgerlens.api import schemas
from ledgerlens.api.problems import ApiProblem, responses
from ledgerlens.api.views import SessionDep, job_out
from ledgerlens.db import models

router = APIRouter(tags=["jobs"])


@router.get("/jobs/{job_id}", operation_id="getJob", responses=responses("not_found"))
def get_job(job_id: int, session: SessionDep) -> schemas.JobOut:
    job = session.get(models.Job, job_id)
    if job is None:
        raise ApiProblem("not_found", f"job {job_id} does not exist")
    return job_out(job)
