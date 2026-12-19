"""P01 offline configuration rehearsal. No provider, SSO or deployment calls."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

Name = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_@.:-]+$")]
Positive = Annotated[int, Field(gt=0)]
Percent = Annotated[int, Field(gt=0, le=100)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Provider(Strict):
    endpoint: str
    model: Name
    region: Name
    retention_days: int = Field(ge=0)
    terms_ref: Name


class Providers(Strict):
    chat: Provider
    embeddings: Provider
    transfer_review: Name

    @model_validator(mode="after")
    def supported(self):
        if (self.chat.endpoint != "https://api.anthropic.com" or
                self.embeddings.endpoint != "https://api.openai.com"):
            raise ValueError("Unsupported endpoint")
        if not self.chat.model.startswith("claude-") or not self.embeddings.model.startswith("text-embedding-"):
            raise ValueError("Provider/model mismatch")
        return self


class Budget(Strict):
    evaluation_usd_cents: Positive
    pilot_usd_cents: Positive
    warning_percent: int = Field(gt=0, lt=100)

    def check(self, phase, spent, estimate):
        if phase not in ("evaluation", "pilot") or any(type(n) is not int or n < 0 for n in (spent, estimate)):
            raise ValueError("Invalid budget request")
        cap = self.evaluation_usd_cents if phase == "evaluation" else self.pilot_usd_cents
        total = spent + estimate
        if total > cap:
            return "deny"
        return "warn" if total * 100 >= cap * self.warning_percent else "allow"


class Access(Strict):
    analysts: list[Name] = Field(min_length=10, max_length=20)
    operators: list[Name] = Field(min_length=1)
    analyst_group: Name
    operator_group: Name

    @model_validator(mode="after")
    def separate(self):
        people = self.analysts + self.operators
        if len(set(p.casefold() for p in people)) != len(people):
            raise ValueError("Duplicate or overlapping subjects")
        if self.analyst_group.casefold() == self.operator_group.casefold():
            raise ValueError("Group collision")
        return self

    def role(self, subject, groups):
        """Review mapping for already verified claims, never authenticate a token."""
        if not isinstance(groups, list) or not all(isinstance(g, str) for g in groups):
            return None
        known = set(groups) & {self.analyst_group, self.operator_group}
        if known == {self.analyst_group} and subject in self.analysts:
            return "analyst"
        if known == {self.operator_group} and subject in self.operators:
            return "operator"
        return None


class Operations(Strict):
    operator: Name
    escalation: Name
    audit_retention_days: Positive
    audit_policy_ref: Name
    lookup_p50_ms: Positive
    multitool_p50_ms: Positive
    lookup_p95_ms: Positive
    multitool_p95_ms: Positive
    recipe_limit_ms: Positive
    task_success_min_percent: Percent
    incorrect_citations_max_percent: int = Field(ge=0, le=100)
    adoption_min_percent: Percent
    pilot_days: Literal[14]

    @model_validator(mode="after")
    def targets(self):
        if self.lookup_p50_ms > self.lookup_p95_ms or self.multitool_p50_ms > self.multitool_p95_ms:
            raise ValueError("Inconsistent percentiles")
        if self.operator.casefold() == self.escalation.casefold():
            raise ValueError("Missing escalation path")
        return self


class Hosting(Strict):
    origin: str
    issuer: str
    client_id: Name
    groups_claim: Name
    session_minutes: Positive
    release_mount: str
    audit_mount: str
    platform: Name
    region: Name
    secret_reference: Name

    @model_validator(mode="after")
    def validate_host(self):
        origin = r"https://[a-z0-9-]+(?:\.[a-z0-9-]+)+"
        if not re.fullmatch(origin, self.origin) or not re.fullmatch(origin + r"(?:/[\w-]+)*", self.issuer):
            raise ValueError("Invalid HTTPS origin or issuer")
        mounts = [PurePosixPath(p) for p in (self.release_mount, self.audit_mount)]
        if any(not re.fullmatch(r"(/[a-zA-Z0-9_-]+)+", p) for p in (self.release_mount, self.audit_mount)):
            raise ValueError("Expected absolute container paths")
        if mounts[0].is_relative_to(mounts[1]) or mounts[1].is_relative_to(mounts[0]):
            raise ValueError("Shared storage")
        return self


class Pilot(Strict):
    mode: Literal["simulation"]
    providers: Providers
    budget: Budget
    access: Access
    operations: Operations
    hosting: Hosting

    @model_validator(mode="after")
    def assigned(self):
        if self.operations.operator not in self.access.operators:
            raise ValueError("Unassigned operator")
        return self

    def report(self):
        host = self.hosting
        body = json.dumps(self.model_dump(), sort_keys=True).encode()
        return {
            "mode": self.mode, "configuration_sha256": hashlib.sha256(body).hexdigest(),
            "deployment_allowed": False, "enrollment_allowed": False, "live_calls_allowed": False,
            "pending": {
                "platform": ["provider terms and data rights", "regions", "spending caps"],
                "operations": ["hosting", "SSO and groups", "audit policy", "targets and escalation"],
                "product": ["roster", "success thresholds"],
            },
            "analysts": len(self.access.analysts), "operators": len(self.access.operators),
            "egress_review": [self.providers.chat.endpoint, self.providers.embeddings.endpoint],
            "oidc": {"issuer": host.issuer, "client_id": host.client_id, "subject": "sub",
                     "groups_claim": host.groups_claim, "redirect_uri": host.origin + "/oidc/callback",
                     "session_minutes": host.session_minutes, "flow": "authorization_code_pkce"},
            "storage": {"read_only_release": host.release_mount, "durable_audit": host.audit_mount},
            "budget_at_cap": {phase: self.budget.check(phase, cap, 1) for phase, cap in
                              (("evaluation", self.budget.evaluation_usd_cents),
                               ("pilot", self.budget.pilot_usd_cents))},
        }


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate field")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    try:
        config = json.loads(args.config.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
        pilot = Pilot.model_validate(config)
    except ValidationError as exc:
        parser.error("Invalid configuration in " + ", ".join(sorted({
            str(e["loc"][0]) if e["loc"] and e["loc"][0] in Pilot.model_fields else "root"
            for e in exc.errors()
        })))
    except (OSError, ValueError):
        parser.error("Unreadable or ambiguous JSON configuration")
    print(json.dumps(pilot.report(), indent=2))


if __name__ == "__main__":
    main()
