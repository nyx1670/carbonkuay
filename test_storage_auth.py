"""
Tests for storage.py and auth.py.

Every test uses tmp_path, so nothing here touches the real data/ directory.
"""

from __future__ import annotations

import json

import pytest

from auth import (
    MIN_PASSWORD_LENGTH,
    AuthError,
    UserExistsError,
    UserStore,
    WeakPasswordError,
    hash_password,
    normalize_username,
    verify_password,
)
from carbon_math.process_energy import MachineSpec, Provenance
from carbon_math.product import (
    ELECTRICITY_ONLY_INCLUSIONS,
    GUIDE_DEFAULT_EXCLUSIONS,
    BoundaryError,
    ProductProfile,
)
from storage import (
    JsonStore,
    ProductRecord,
    SchemaVersionError,
    StorageError,
    Workspace,
    machine_spec_from_dict,
    machine_spec_to_dict,
    product_profile_from_dict,
    product_profile_to_dict,
)

GOOD_PASSWORD = "correct-horse-battery"


def _profile(code: str = "UNI-0001") -> ProductProfile:
    return ProductProfile(
        product_code=code,
        good_part_criteria="passes inspection after CNC2",
        included=ELECTRICITY_ONLY_INCLUSIONS,
        excluded=GUIDE_DEFAULT_EXCLUSIONS,
        reporting_period="2026-10",
        machines=(
            MachineSpec("CNC1", 12.0, 8.0, 1.5, 2.0, model="NLX 2500/700"),
            MachineSpec(
                "CNC2", 8.0, 6.0, 1.5, 2.0,
                cutting_power_provenance=Provenance.MEASURED,
            ),
        ),
    )


def _record(code: str = "UNI-0001") -> ProductRecord:
    return ProductRecord(
        profile=_profile(code),
        activity_lines=[{"type": "Electricity", "quantity": 1200.0}],
        buyers=[{"name": "Buyer A", "income": 500000.0}],
        production_quantity=400.0,
        location="Japan",
    )


# ===========================================================================
# JsonStore
# ===========================================================================

def test_missing_file_reads_as_default(tmp_path):
    store = JsonStore(tmp_path / "nope.json", default={"users": {}})
    assert store.read()["users"] == {}


def test_write_then_read_round_trips(tmp_path):
    store = JsonStore(tmp_path / "s.json")
    store.write({"hello": "สวัสดี"})
    assert store.read()["hello"] == "สวัสดี"


def test_thai_text_is_not_escaped_on_disk(tmp_path):
    """Readable in a text editor is the whole point of choosing JSON."""
    store = JsonStore(tmp_path / "s.json")
    store.write({"note": "ชิ้นดี"})
    assert "ชิ้นดี" in (tmp_path / "s.json").read_text(encoding="utf-8")


def test_corrupt_file_raises_with_a_usable_message(tmp_path):
    path = tmp_path / "s.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(StorageError) as exc:
        JsonStore(path).read()
    assert "not valid JSON" in str(exc.value)


def test_a_newer_schema_is_refused_not_guessed(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"schema_version": 999}), encoding="utf-8")
    with pytest.raises(SchemaVersionError):
        JsonStore(path).read()


def test_second_write_leaves_a_backup(tmp_path):
    store = JsonStore(tmp_path / "s.json")
    store.write({"v": 1})
    store.write({"v": 2})
    backup = tmp_path / "s.json.bak"
    assert backup.exists()
    assert json.loads(backup.read_text())["v"] == 1


def test_no_temp_files_are_left_behind(tmp_path):
    store = JsonStore(tmp_path / "s.json")
    store.write({"v": 1})
    assert not list(tmp_path.glob("*.tmp"))


# ===========================================================================
# Serialization
# ===========================================================================

def test_machine_spec_round_trips():
    m = MachineSpec(
        "CNC1", 12.0, 8.0, 1.5, 2.0,
        model="NLX 2500/700", meter_point="MDB-3",
        idle_power_provenance=Provenance.MEASURED,
    )
    assert machine_spec_from_dict(machine_spec_to_dict(m)) == m


def test_product_profile_round_trips():
    p = _profile()
    assert product_profile_from_dict(product_profile_to_dict(p)) == p


def test_missing_provenance_reads_back_as_assumed():
    """A record written before provenance existed must not look measured."""
    raw = machine_spec_to_dict(MachineSpec("CNC1", 12.0, 8.0, 1.5, 2.0))
    del raw["cutting_power_provenance"]
    assert machine_spec_from_dict(raw).cutting_power_provenance is Provenance.ASSUMED


def test_unknown_provenance_raises():
    raw = machine_spec_to_dict(MachineSpec("CNC1", 12.0, 8.0, 1.5, 2.0))
    raw["idle_power_provenance"] = "VIBES"
    with pytest.raises(StorageError):
        machine_spec_from_dict(raw)


def test_stored_record_without_a_boundary_is_refused_on_read():
    """ProductProfile's validation still applies coming off disk."""
    raw = product_profile_to_dict(_profile())
    raw["excluded"] = []
    raw["declared_complete"] = False
    with pytest.raises(BoundaryError):
        product_profile_from_dict(raw)


def test_incomplete_record_names_the_missing_field():
    with pytest.raises(StorageError) as exc:
        product_profile_from_dict({"product_code": "X"})
    assert "good_part_criteria" in str(exc.value)


# ===========================================================================
# Workspace -- several products per user
# ===========================================================================

def test_products_start_empty(tmp_path):
    assert Workspace(tmp_path).list_products("alice") == []


def test_save_and_get_round_trips(tmp_path):
    ws = Workspace(tmp_path)
    ws.save_product("alice", _record())
    got = ws.get_product("alice", "UNI-0001")
    assert got.profile == _profile()
    assert got.production_quantity == 400.0
    assert got.buyers[0]["name"] == "Buyer A"


def test_several_products_coexist(tmp_path):
    ws = Workspace(tmp_path)
    for code in ("UNI-0001", "UNI-0002", "UNI-0003"):
        ws.save_product("alice", _record(code))
    assert ws.list_products("alice") == ["UNI-0001", "UNI-0002", "UNI-0003"]


def test_users_cannot_see_each_others_products(tmp_path):
    ws = Workspace(tmp_path)
    ws.save_product("alice", _record("ALICE-1"))
    ws.save_product("bob", _record("BOB-1"))
    assert ws.list_products("alice") == ["ALICE-1"]
    assert ws.list_products("bob") == ["BOB-1"]
    with pytest.raises(StorageError):
        ws.get_product("bob", "ALICE-1")


def test_saving_twice_keeps_created_at_and_moves_updated_at(tmp_path):
    ws = Workspace(tmp_path)
    first = ws.save_product("alice", _record())
    second = ws.save_product("alice", _record())
    assert second.created_at == first.created_at
    assert second.updated_at >= first.updated_at


def test_delete_removes_only_that_product(tmp_path):
    ws = Workspace(tmp_path)
    ws.save_product("alice", _record("A"))
    ws.save_product("alice", _record("B"))
    ws.delete_product("alice", "A")
    assert ws.list_products("alice") == ["B"]


def test_deleting_a_missing_product_raises(tmp_path):
    with pytest.raises(StorageError):
        Workspace(tmp_path).delete_product("alice", "ghost")


def test_duplicate_copies_boundary_and_machines(tmp_path):
    ws = Workspace(tmp_path)
    ws.save_product("alice", _record("UNI-0001"))
    clone = ws.duplicate_product("alice", "UNI-0001", "UNI-0002")
    assert clone.profile.product_code == "UNI-0002"
    assert clone.profile.machines == _profile().machines
    assert clone.profile.excluded == GUIDE_DEFAULT_EXCLUSIONS


def test_duplicate_refuses_to_clobber(tmp_path):
    ws = Workspace(tmp_path)
    ws.save_product("alice", _record("A"))
    ws.save_product("alice", _record("B"))
    with pytest.raises(StorageError):
        ws.duplicate_product("alice", "A", "B")


def test_summaries_do_not_rebuild_profiles(tmp_path):
    """One broken product must not make the whole list unopenable."""
    ws = Workspace(tmp_path)
    ws.save_product("alice", _record("GOOD"))
    raw = ws.store.read()
    raw["users"]["alice"]["products"]["BROKEN"] = {
        "profile": {"product_code": "BROKEN"},  # invalid on purpose
        "activity_lines": [],
        "buyers": [],
    }
    ws.store.write(raw)
    codes = [row["product_code"] for row in ws.product_summaries("alice")]
    assert codes == ["BROKEN", "GOOD"]


# ===========================================================================
# Export / import
# ===========================================================================

def test_export_then_import_into_a_fresh_store(tmp_path):
    source = Workspace(tmp_path / "a")
    source.save_product("alice", _record("UNI-0001"))
    payload = source.export_products("alice")

    target = Workspace(tmp_path / "b")
    assert target.import_products("alice", payload) == ["UNI-0001"]
    assert target.get_product("alice", "UNI-0001").profile == _profile()


def test_import_refuses_to_clobber_by_default(tmp_path):
    ws = Workspace(tmp_path)
    ws.save_product("alice", _record("UNI-0001"))
    payload = ws.export_products("alice")
    with pytest.raises(StorageError):
        ws.import_products("alice", payload)


def test_import_overwrites_when_asked(tmp_path):
    ws = Workspace(tmp_path)
    ws.save_product("alice", _record("UNI-0001"))
    payload = ws.export_products("alice")
    assert ws.import_products("alice", payload, overwrite=True) == ["UNI-0001"]


def test_import_validates_before_writing(tmp_path):
    ws = Workspace(tmp_path)
    with pytest.raises(StorageError):
        ws.import_products("alice", {"products": {"X": {"profile": {}}}})
    assert ws.list_products("alice") == []


# ===========================================================================
# auth -- password handling
# ===========================================================================

def test_password_is_never_stored_in_plaintext(tmp_path):
    store = UserStore(tmp_path)
    store.create_user("alice", GOOD_PASSWORD)
    on_disk = (tmp_path / "users.json").read_text(encoding="utf-8")
    assert GOOD_PASSWORD not in on_disk


def test_correct_password_verifies():
    cred = hash_password(GOOD_PASSWORD)
    assert verify_password(GOOD_PASSWORD, cred)


def test_wrong_password_does_not_verify():
    cred = hash_password(GOOD_PASSWORD)
    assert not verify_password(GOOD_PASSWORD + "x", cred)


def test_same_password_gets_a_different_salt_each_time():
    a = hash_password(GOOD_PASSWORD)
    b = hash_password(GOOD_PASSWORD)
    assert a["salt"] != b["salt"]
    assert a["hash"] != b["hash"]


def test_short_passwords_are_refused():
    with pytest.raises(WeakPasswordError):
        hash_password("x" * (MIN_PASSWORD_LENGTH - 1))


def test_iteration_count_is_stored_so_cost_can_be_raised_later():
    cred = hash_password(GOOD_PASSWORD, iterations=1000)
    assert cred["iterations"] == 1000
    assert verify_password(GOOD_PASSWORD, cred)


# ===========================================================================
# auth -- accounts
# ===========================================================================

def test_first_run_is_empty(tmp_path):
    assert UserStore(tmp_path).is_empty()


def test_create_then_authenticate(tmp_path):
    store = UserStore(tmp_path)
    store.create_user("Alice", GOOD_PASSWORD, display_name="Alice W.")
    user = store.authenticate("alice", GOOD_PASSWORD)
    assert user.username == "alice"
    assert user.display_name == "Alice W."


def test_usernames_are_case_insensitive(tmp_path):
    store = UserStore(tmp_path)
    store.create_user("Alice", GOOD_PASSWORD)
    assert store.authenticate("ALICE", GOOD_PASSWORD).username == "alice"
    assert normalize_username("  Alice  ") == "alice"


def test_duplicate_username_is_refused(tmp_path):
    store = UserStore(tmp_path)
    store.create_user("alice", GOOD_PASSWORD)
    with pytest.raises(UserExistsError):
        store.create_user("ALICE", GOOD_PASSWORD)


def test_wrong_password_is_refused(tmp_path):
    store = UserStore(tmp_path)
    store.create_user("alice", GOOD_PASSWORD)
    with pytest.raises(AuthError):
        store.authenticate("alice", "wrong-password-here")


def test_unknown_and_wrong_give_the_same_message(tmp_path):
    """The form must not confirm which usernames exist."""
    store = UserStore(tmp_path)
    store.create_user("alice", GOOD_PASSWORD)
    with pytest.raises(AuthError) as unknown:
        store.authenticate("nobody", GOOD_PASSWORD)
    with pytest.raises(AuthError) as wrong:
        store.authenticate("alice", "wrong-password-here")
    assert str(unknown.value) == str(wrong.value)


def test_set_password_invalidates_the_old_one(tmp_path):
    store = UserStore(tmp_path)
    store.create_user("alice", GOOD_PASSWORD)
    store.set_password("alice", "a-brand-new-password")
    with pytest.raises(AuthError):
        store.authenticate("alice", GOOD_PASSWORD)
    assert store.authenticate("alice", "a-brand-new-password").username == "alice"


def test_last_login_is_recorded(tmp_path):
    store = UserStore(tmp_path)
    store.create_user("alice", GOOD_PASSWORD)
    assert store.list_users()[0].last_login_at == ""
    store.authenticate("alice", GOOD_PASSWORD)
    assert store.list_users()[0].last_login_at != ""


def test_delete_user(tmp_path):
    store = UserStore(tmp_path)
    store.create_user("alice", GOOD_PASSWORD)
    store.delete_user("alice")
    assert store.is_empty()


def test_users_and_products_live_in_separate_files(tmp_path):
    """Credentials must not sit in the same blob as supplier data."""
    UserStore(tmp_path).create_user("alice", GOOD_PASSWORD)
    Workspace(tmp_path).save_product("alice", _record())
    assert (tmp_path / "users.json").exists()
    assert (tmp_path / "workspace.json").exists()
    assert GOOD_PASSWORD not in (tmp_path / "workspace.json").read_text(encoding="utf-8")
