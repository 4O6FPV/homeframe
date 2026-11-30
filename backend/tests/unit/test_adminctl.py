"""Account recovery.

A password is an Argon2id hash and is not reversible, so "I have forgotten it"
has two answers: a reset, or a reinstall. Without this the answer was the
second one — on a system holding a house's dashboards, panels and credentials,
an absurd price for a forgotten password.

It is a command rather than an endpoint on purpose. Anything reachable over
HTTP that can reset an admin password is a way in for whoever reaches it; this
needs shell access to the machine the data is already on, which grants nothing
that was not already available.
"""

from __future__ import annotations

from homeframe.adminctl import _list, _reset
from homeframe.models.dashboard import Dashboard
from tests.doubles.boards import window_board


class FakeUsers:
    def __init__(self, users):
        self._users = {user.id: user for user in users}
        self.set_calls = []

    def list_ids(self):
        return sorted(self._users)

    def get(self, user_id):
        return self._users.get(user_id)

    def set_password(self, user, password, *, must_change=False):
        self.set_calls.append((user.id, password, must_change))
        return user


class FakeCtx:
    def __init__(self, users):
        self.users = users


def user(user_id="alex", must_change=False):
    from homeframe.auth.users import User

    return User(
        id=user_id, name="Alex", password_hash="$argon2id$fake",
        must_change_password=must_change,
    )


def test_resetting_marks_the_password_as_issued_not_chosen(capsys) -> None:
    # It is typed by whoever runs this and printed to a terminal, so it is a
    # password somebody other than the owner has seen. The admin insists on a
    # fresh one at the next login rather than trusting they will get round to it.
    users = FakeUsers([user()])
    assert _reset(FakeCtx(users), "alex", None) == 0

    _user_id, password, must_change = users.set_calls[0]
    assert must_change is True
    assert len(password) >= 12


def test_a_generated_password_is_printed_once(capsys) -> None:
    users = FakeUsers([user()])
    _reset(FakeCtx(users), "alex", None)

    out = capsys.readouterr().out
    _user_id, password, _ = users.set_calls[0]
    assert password in out
    assert "alex" in out


def test_a_chosen_password_is_never_echoed(capsys) -> None:
    # Somebody who typed it already knows it, and printing it puts it in the
    # shell history of whoever is watching over their shoulder.
    users = FakeUsers([user()])
    _reset(FakeCtx(users), "alex", "a-long-enough-one")

    assert "a-long-enough-one" not in capsys.readouterr().out


def test_a_short_password_is_refused(capsys) -> None:
    users = FakeUsers([user()])
    assert _reset(FakeCtx(users), "alex", "short") == 1
    assert users.set_calls == []


def test_an_unknown_account_says_what_to_do(capsys) -> None:
    # The likeliest reason for this is not knowing the username either.
    users = FakeUsers([user()])
    assert _reset(FakeCtx(users), "nobody", None) == 1
    assert "list" in capsys.readouterr().err


def test_listing_flags_an_account_that_owes_a_password_change(capsys) -> None:
    users = FakeUsers([user(must_change=True)])
    _list(FakeCtx(users))
    assert "must change" in capsys.readouterr().out


def test_listing_an_empty_install_explains_itself(capsys) -> None:
    _list(FakeCtx(FakeUsers([])))
    assert "setup wizard" in capsys.readouterr().out


# --- create-viewer / assign ---------------------------------------------------
#
# Enrollment lives here for the same reason recovery does: until the admin's
# Users screen exists, the alternative was a hand-built curl with a session
# cookie and a CSRF header — a price that meant nobody enrolled anybody.


class CreatingFakeUsers(FakeUsers):
    def __init__(self, users):
        super().__init__(users)
        self.created = []
        self.saved = []

    def create(self, user_id, name, password, role="admin", *,
               person_entity_id=None, dashboard_id=None, must_change_password=False):
        from homeframe.auth.users import User

        if user_id in self._users:
            raise ValueError(f"User {user_id!r} already exists")
        made = User(
            id=user_id, name=name, password_hash="$argon2id$fake", role=role,
            person_entity_id=person_entity_id, dashboard_id=dashboard_id,
            must_change_password=must_change_password,
        )
        self.created.append((user_id, password, role, person_entity_id, dashboard_id))
        self._users[user_id] = made
        return made

    def save(self, user):
        self.saved.append(user)
        self._users[user.id] = user


class FakeDashboards:
    def __init__(self, published=()):
        self._published = set(published)

    def get_published(self, dashboard_id):
        if dashboard_id not in self._published:
            return None
        return Dashboard.model_validate(window_board(dashboard_id))


class EnrollCtx(FakeCtx):
    def __init__(self, users, published=()):
        super().__init__(users)
        self.dashboards = FakeDashboards(published)


def test_create_viewer_is_always_a_viewer_with_an_issued_password(capsys) -> None:
    from homeframe.adminctl import _create_viewer

    users = CreatingFakeUsers([])
    ctx = EnrollCtx(users, published={"phone"})
    assert _create_viewer(ctx, "sam", "Sam", "person.sam", "phone", None) == 0

    user_id, password, role, person, dashboard = users.created[0]
    assert (user_id, role, person, dashboard) == ("sam", "viewer", "person.sam", "phone")
    assert len(password) >= 12
    out = capsys.readouterr().out
    assert password in out
    assert "/panel" in out


def test_create_viewer_refuses_an_unpublished_entry_board(capsys) -> None:
    # Same rule as the HTTP API: an unpublished entry board would make /panel
    # a blank refusal, discovered by whoever is holding the phone.
    from homeframe.adminctl import _create_viewer

    users = CreatingFakeUsers([])
    ctx = EnrollCtx(users, published=set())
    assert _create_viewer(ctx, "sam", None, None, "phone-draft", None) == 1
    assert users.created == []
    assert "published" in capsys.readouterr().err


def test_create_viewer_refuses_a_bare_name_where_an_entity_belongs(capsys) -> None:
    from homeframe.adminctl import _create_viewer

    users = CreatingFakeUsers([])
    ctx = EnrollCtx(users, published={"phone"})
    assert _create_viewer(ctx, "sam", None, "sam", "phone", None) == 1
    assert users.created == []
    assert "person.sam" in capsys.readouterr().err


def test_create_viewer_points_an_existing_id_at_assign(capsys) -> None:
    from homeframe.adminctl import _create_viewer

    users = CreatingFakeUsers([user()])
    ctx = EnrollCtx(users, published={"phone"})
    assert _create_viewer(ctx, "alex", None, None, "phone", None) == 1
    assert "assign" in capsys.readouterr().err


def test_assign_links_a_person_and_board_to_an_existing_account(capsys) -> None:
    from homeframe.adminctl import _assign

    users = CreatingFakeUsers([user()])
    ctx = EnrollCtx(users, published={"phone"})
    assert _assign(ctx, "alex", "person.alex", "phone", False, False) == 0

    saved = users.saved[0]
    assert saved.person_entity_id == "person.alex"
    assert saved.dashboard_id == "phone"


def test_assign_with_nothing_to_change_is_an_error_not_a_shrug(capsys) -> None:
    from homeframe.adminctl import _assign

    users = CreatingFakeUsers([user()])
    ctx = EnrollCtx(users, published=set())
    assert _assign(ctx, "alex", None, None, False, False) == 1
    assert users.saved == []


def test_assign_can_unlink_with_the_clear_flags(capsys) -> None:
    from homeframe.adminctl import _assign

    users = CreatingFakeUsers([user()])
    ctx = EnrollCtx(users, published=set())
    assert _assign(ctx, "alex", None, None, True, True) == 0
    saved = users.saved[0]
    assert saved.person_entity_id is None
    assert saved.dashboard_id is None


# --- discovery-secret ---------------------------------------------------------
#
# The three installed panels predate the secret, and install.sh — the only
# other writer — rotates the token and runs apt. Printing it is how the
# operator gets server.discovery_secret into an existing toml.


class FakeSecrets:
    def __init__(self, stored=None):
        self.stored = dict(stored or {})
        self.set_calls = []

    def get(self, key, default=None):
        return self.stored.get(key, default)

    def set(self, key, value):
        self.set_calls.append((key, value))
        self.stored[key] = value


class SecretCtx(FakeCtx):
    def __init__(self, secrets):
        super().__init__(FakeUsers([]))
        self.secrets = secrets


def test_discovery_secret_prints_the_stored_value(capsys) -> None:
    from homeframe.adminctl import _discovery_secret

    secrets = FakeSecrets({"discovery_secret": "already-minted"})
    assert _discovery_secret(SecretCtx(secrets)) == 0
    assert capsys.readouterr().out.strip() == "already-minted"
    assert secrets.set_calls == [], "an existing secret is never replaced"


def test_discovery_secret_mints_one_when_absent(capsys) -> None:
    # A fresh install must print a value, not an error: every panel it
    # provisions from here on carries this one.
    from homeframe.adminctl import _discovery_secret

    secrets = FakeSecrets()
    assert _discovery_secret(SecretCtx(secrets)) == 0
    # The last line: a first-use mint logs `discovery_secret_created` above it.
    printed = capsys.readouterr().out.strip().splitlines()[-1]
    assert len(printed) >= 32
    assert secrets.set_calls == [("discovery_secret", printed)]


# --- moving the server ---------------------------------------------------------


class StoredUrls(dict):
    def set(self, key, value):
        self[key] = value


def _rebase_ctx(urls):
    from types import SimpleNamespace

    secrets = StoredUrls({f"fully.{pid}.start_url": url for pid, url in urls.items()})
    panels = [SimpleNamespace(id=pid) for pid in ["livingroomtab", "desk", *urls]]
    return SimpleNamespace(panels=SimpleNamespace(list=lambda: panels), secrets=secrets)


def test_rebase_moves_only_the_origin_and_never_prints_the_token(capsys) -> None:
    """Phase 3 moved the server; the Fully bridge re-asserts the stored URL,
    so the stored URL has to follow, path and device token intact."""
    from homeframe.adminctl import _rebase_origin

    ctx = _rebase_ctx({"tab": "http://192.0.2.71:8080/panel?token=SECRET-TOKEN"})
    assert _rebase_origin(ctx, "http://192.0.2.10:8080") == 0
    assert ctx.secrets["fully.tab.start_url"] == "http://192.0.2.10:8080/panel?token=SECRET-TOKEN"
    out = capsys.readouterr().out
    assert "SECRET-TOKEN" not in out and "1 tablet(s) re-pointed" in out


def test_rebase_refuses_something_that_is_not_an_origin(capsys) -> None:
    from homeframe.adminctl import _rebase_origin

    ctx = _rebase_ctx({"tab": "http://192.0.2.71:8080/panel?token=x"})
    assert _rebase_origin(ctx, "192.0.2.10") == 1
    assert _rebase_origin(ctx, "http://192.0.2.10:8080/panel") == 1
    assert ctx.secrets["fully.tab.start_url"].startswith("http://192.0.2.71:8080")
