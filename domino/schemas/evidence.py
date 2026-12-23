from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, FiniteFloat, StringConstraints


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True,
                              hide_input_in_errors=True)


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Number = FiniteFloat


class EvidenceStatus(StrEnum):
    USER_PROVIDED = "user_provided"
    EVIDENCE_SUPPORTED = "evidence_supported"
    CALCULATED = "calculated"
    UNVERIFIED_ASSUMPTION = "unverified_assumption"
    AI_HYPOTHESIS = "ai_hypothesis"
