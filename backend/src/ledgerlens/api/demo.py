"""The demo case library and workspaces: ``/demo-cases`` and ``/workspaces``."""

from fastapi import APIRouter, Response, status
from sqlalchemy import select

from ledgerlens.api import schemas
from ledgerlens.api.problems import ApiProblem, responses
from ledgerlens.api.views import ServicesDep, SessionDep, workspace_out
from ledgerlens.db import models
from ledgerlens.demo.workspaces import create_workspace as create
from ledgerlens.demo.workspaces import delete_workspace as delete

router = APIRouter(tags=["demo"])


@router.get("/demo-cases", operation_id="listDemoCases", responses=responses())
def list_demo_cases(services: ServicesDep) -> list[schemas.DemoCaseOut]:
    """Development cases only. Answer keys are never loaded."""
    documents = services.catalogue.extraction_documents
    return [
        schemas.DemoCaseOut(
            id=case.id,
            source=case.source,
            dataset=case.dataset,
            case=case.case,
            title=case.title,
            tag=case.tag,
            sample_document=case.sample,
            extraction_modes=(
                ["rules", "recorded", "live"]
                if case.source == "matching" and services.recordings.available(documents[case.case])
                else ["rules", "live"]
            ),
        )
        for case in services.catalogue.cases()
    ]


@router.post(
    "/workspaces",
    operation_id="createWorkspace",
    status_code=status.HTTP_201_CREATED,
    responses=responses("not_found"),
)
def create_workspace(
    body: schemas.CreateWorkspace, services: ServicesDep, session: SessionDep
) -> schemas.WorkspaceOut:
    """Load a demo case into a new workspace: its suppliers, PO revisions, authorizations,
    goods receipts and prior invoices. Each call creates a new, independent workspace."""
    case = services.catalogue.get(body.demo_case_id)
    if case is None:
        raise ApiProblem("not_found", f"demo case {body.demo_case_id!r} does not exist")
    with session.begin():
        workspace = create(session, services, case)
        return workspace_out(session, workspace)


@router.get("/workspaces", operation_id="listWorkspaces", responses=responses())
def list_workspaces(session: SessionDep) -> list[schemas.WorkspaceOut]:
    workspaces = session.scalars(select(models.Workspace).order_by(models.Workspace.id.desc()))
    return [workspace_out(session, w) for w in workspaces]


@router.get(
    "/workspaces/{workspace_id}", operation_id="getWorkspace", responses=responses("not_found")
)
def get_workspace(workspace_id: int, session: SessionDep) -> schemas.WorkspaceOut:
    workspace = session.get(models.Workspace, workspace_id)
    if workspace is None:
        raise ApiProblem("not_found", f"workspace {workspace_id} does not exist")
    return workspace_out(session, workspace)


@router.delete(
    "/workspaces/{workspace_id}",
    operation_id="deleteWorkspace",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=responses("not_found", "job_in_progress", "workspace_read_only"),
)
def delete_workspace(workspace_id: int, services: ServicesDep, session: SessionDep) -> Response:
    """Delete the workspace and everything in it. Refused while one of its jobs runs, and
    always for the workspace of data from before workspaces. The live budget already spent
    is kept."""
    delete(session, services, workspace_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
