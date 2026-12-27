"""What the web app may say about its own crash (Parth — NFR-08, NFR-14, ADR-68).

Every field has a pattern that leaves no room for a sentence, because the route is public and what
people wrote must not end up in a log.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Position = Annotated[int, Field(ge=0, le=100_000_000)]


class ClientFrame(BaseModel):
    file: str = Field(
        pattern=r"^/assets/[A-Za-z0-9_.-]{1,120}\.js$", description="One of our own files"
    )
    function: str = Field(default="", pattern=r"^[A-Za-z0-9_$.<>]{0,80}$")
    line: Position
    column: Position


class ClientErrorReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(
        pattern=r"^[A-Za-z_$][A-Za-z0-9_$]{0,60}$", description="`TypeError`; never the message"
    )
    kind: Literal["page", "error", "promise"] = Field(
        description="A page that could not be drawn, an uncaught error, or an unhandled promise"
    )
    page: str = Field(
        pattern=r"^/[A-Za-z0-9/:*_-]{0,160}$",
        description="The route as the app names it, `/w/:workspaceId/members`; never an address",
    )
    frames: list[ClientFrame] = Field(max_length=30, description="The stack, innermost first")
