import pytest

from careops.core.errors import AuthenticationError
from careops.core.security import (
    create_token,
    decode_token,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    mask_secret,
    verify_password,
)
from careops.core.validation import Email
from careops.phi.masking import PHIKind, mask_row, redact_text
from careops.rbac.policy import (
    APPROVER_ROLES,
    ROLE_PERMISSIONS,
    ActionCategory,
    Permission,
    Role,
    can_approve,
    has_permission,
    permissions_for,
)


class TestPolicy:
    def test_every_consequential_category_has_an_approver_besides_admin(self) -> None:
        for category in ActionCategory:
            assert APPROVER_ROLES[category] - {Role.ADMIN}, category

    def test_auditor_is_read_only(self) -> None:
        assert not has_permission([Role.AUDITOR], Permission.AGENTS_RUN)
        assert not any(can_approve([Role.AUDITOR], c) for c in ActionCategory)

    def test_analyst_cannot_take_consequential_actions(self) -> None:
        perms = ROLE_PERMISSIONS[Role.ANALYST]
        assert Permission.TICKETS_WRITE not in perms
        assert Permission.NOTIFICATIONS_SEND not in perms
        assert Permission.FINANCE_DECIDE not in perms

    def test_finance_decisions_need_finance_approver(self) -> None:
        assert can_approve(["finance_approver"], ActionCategory.FINANCIAL)
        assert not can_approve(["ops_manager"], ActionCategory.FINANCIAL)

    def test_multi_role_union_and_unknown_roles_ignored(self) -> None:
        perms = permissions_for(["analyst", "auditor", "not-a-role"])
        assert Permission.DATA_QUERY in perms and Permission.AUDIT_READ in perms


class TestSecurity:
    def test_password_hashing(self) -> None:
        h = hash_password("s3cret-Pass")
        assert h != "s3cret-Pass"
        assert verify_password("s3cret-Pass", h)
        assert not verify_password("wrong", h)

    def test_token_roundtrip_and_type_confusion(self) -> None:
        token, jti = create_token("user-1", "access", {"roles": ["analyst"]})
        payload = decode_token(token, "access")
        assert payload["sub"] == "user-1" and payload["jti"] == jti
        with pytest.raises(AuthenticationError):
            decode_token(token, "refresh")

    def test_tampered_token_rejected(self) -> None:
        token, _ = create_token("user-1", "access")
        head, body, sig = token.split(".")
        with pytest.raises(AuthenticationError):
            decode_token(f"{head}.{body}.{sig[::-1]}", "access")

    def test_secret_encryption(self) -> None:
        ct = encrypt_secret("sk-live-abcdef123456")
        assert "abcdef" not in ct
        assert decrypt_secret(ct) == "sk-live-abcdef123456"
        assert "abcdef12" not in mask_secret("sk-live-abcdef123456")


class TestPHI:
    def test_redact_text(self) -> None:
        text, counts = redact_text(
            "Pt MRN: 10004567, SSN 912-55-1234, call 602-555-0123 or jane@example.org, DOB: 1980-02-03"
        )
        for raw in ("10004567", "912-55-1234", "602-555-0123", "jane@example.org", "1980-02-03"):
            assert raw not in text
        assert counts == {"mrn": 1, "ssn": 1, "phone": 1, "email": 1, "date": 1}

    def test_mask_row_is_deterministic_and_minimising(self) -> None:
        kinds = {"mrn": PHIKind.MRN, "dob": PHIKind.DATE, "zip_code": PHIKind.ZIP}
        row = {"mrn": "10000042", "dob": "1980-02-03", "zip_code": "85004", "facility": "AZ-HOS01"}
        a, b = mask_row(row, kinds), mask_row(row, kinds)
        assert a == b
        assert a["mrn"] != "10000042" and a["dob"] == "1980" and a["zip_code"] == "850**"
        assert a["facility"] == "AZ-HOS01"


class TestEmail:
    @pytest.mark.parametrize("value", ["admin@careops.local", "Ops.Manager+x@Northwind-Health.example"])
    def test_accepts_internal_domains(self, value: str) -> None:
        from pydantic import TypeAdapter

        assert TypeAdapter(Email).validate_python(value).endswith(value.split("@")[1].lower())

    @pytest.mark.parametrize("value", ["no-at-sign", "a@b", "a@-bad.com", "a b@c.com"])
    def test_rejects_malformed(self, value: str) -> None:
        from pydantic import TypeAdapter, ValidationError

        with pytest.raises(ValidationError):
            TypeAdapter(Email).validate_python(value)
