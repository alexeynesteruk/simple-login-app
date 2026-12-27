import arrow
import pytest
from flask import url_for

from app import config
from app.dashboard.views.alias_contact_manager import (
    get_contact_infos,
)
from app.db import Session
from app.models import (
    ApiKey,
    Alias,
    Contact,
    EmailLog,
)
from tests.utils import (
    create_new_user,
    fix_rate_limit_after_request,
    login,
    random_email,
    random_string,
)


def test_add_contact_success(flask_client):
    user = login(flask_client)
    alias = Alias.filter(Alias.user_id == user.id).first()
    assert alias is not None

    assert Contact.filter_by(user_id=user.id).count() == 0

    email = random_email()
    # <<< Create a new contact >>>
    flask_client.post(
        url_for("dashboard.alias_contact_manager", alias_id=alias.id),
        data={
            "form-name": "create",
            "email": email,
        },
        follow_redirects=True,
    )
    # a new contact is added
    assert Contact.filter_by(user_id=user.id).count() == 1
    contact = Contact.filter_by(user_id=user.id).first()
    assert contact.website_email == email

    # <<< Create a new contact using a full email format >>>
    email = random_email()
    flask_client.post(
        url_for("dashboard.alias_contact_manager", alias_id=alias.id),
        data={
            "form-name": "create",
            "email": f"First Last <{email}>",
        },
        follow_redirects=True,
    )
    # a new contact is added
    assert Contact.filter_by(user_id=user.id).count() == 2
    contact = (
        Contact.filter_by(user_id=user.id).filter(Contact.id != contact.id).first()
    )
    assert contact.website_email == email
    assert contact.name == "First Last"

    # <<< Create a new contact with invalid email address >>>
    r = flask_client.post(
        url_for("dashboard.alias_contact_manager", alias_id=alias.id),
        data={
            "form-name": "create",
            "email": "with space@gmail.com",
        },
        follow_redirects=True,
    )

    # no new contact is added
    assert Contact.filter_by(user_id=user.id).count() == 2
    assert "Invalid email format. Email must be either email@example.com" in str(r.data)


NB_CONTACTS = config.PAGE_LIMIT + 10
TIE_INDEX = NB_CONTACTS - 1  # newest contact: lands at the top of page 0
NAMED = {3: "Alice Wonder", 5: "alice smith", 7: "Bob ALICE"}


def _log(user, alias, contact, created_at, is_reply=False, blocked=False) -> EmailLog:
    return EmailLog.create(
        user_id=user.id,
        contact_id=contact.id,
        alias_id=alias.id,
        is_reply=is_reply,
        blocked=blocked,
        created_at=created_at,
    )


def _make_contact(user, alias, website_email, created_at, name=None) -> Contact:
    contact = Contact.create(
        user_id=user.id,
        alias_id=alias.id,
        website_email=website_email,
        name=name,
        reply_email=f"{random_string(12)}@sl.lan",
        created_at=created_at,
    )
    Session.flush()  # assign contact.id, needed by the email logs
    return contact


@pytest.fixture
def contact_data(flask_client):
    """Every contact has a distinct latest activity, except TIE_INDEX whose two
    latest logs share a timestamp."""
    user = create_new_user()
    alias = Alias.create_new_random(user)
    other_alias = Alias.create_new_random(user)
    other_user = create_new_user()
    foreign_alias = Alias.create_new_random(other_user)
    Session.flush()

    base = arrow.utcnow().shift(days=-100)
    contacts = []
    for i in range(NB_CONTACTS):
        created = base.shift(hours=i)
        contact = _make_contact(
            user, alias, f"c{i}@Example{i % 3}.com", created, NAMED.get(i)
        )
        contacts.append(contact)
        if i % 4 == 0 and i != TIE_INDEX:
            continue  # no logs
        _log(user, alias, contact, created.shift(minutes=10))  # forward
        if i % 2 == 0:
            _log(user, alias, contact, created.shift(minutes=20), is_reply=True)
        if i % 3 == 0:
            _log(user, alias, contact, created.shift(minutes=5), blocked=True)
        if i == TIE_INDEX:
            _log(user, alias, contact, created.shift(minutes=40))
            _log(user, alias, contact, created.shift(minutes=40), is_reply=True)

    # same emails in other aliases (same user, other user): must never show up
    for a, u in ((other_alias, user), (foreign_alias, other_user)):
        for i in range(3):
            c = _make_contact(u, a, f"c{i}@Example{i}.com", base, "Alice Other")
            _log(u, a, c, base.shift(minutes=1))
    Session.commit()
    return user, alias, other_alias, foreign_alias, contacts


SEARCHES = [
    "",
    "c3@example0.com",
    "c1",
    "example2.com",
    "wonder",
    "a",
    "ALICE",
    "EXAMPLE1",
    "no-such-thing",
]


@pytest.mark.parametrize("query", SEARCHES)
@pytest.mark.parametrize("page", [0, 1])
def test_contact_search_pagination(contact_data, query, page):
    _, alias, _, _, contacts = contact_data
    # Fixture contacts are an hour apart, with all activity within 40 minutes.
    matches = [
        c.id
        for c in reversed(contacts)
        if query.lower() in c.website_email.lower()
        or query.lower() in (c.name or "").lower()
    ]
    start = page * config.PAGE_LIMIT
    results = get_contact_infos(alias, page=page, query=query)
    assert [i.contact.id for i in results] == matches[start : start + config.PAGE_LIMIT]


def test_tied_latest_logs_show_contact_once(contact_data):
    _, alias, _, _, contacts = contact_data
    (info,) = get_contact_infos(alias, contact_id=contacts[TIE_INDEX].id)
    assert info.latest_email_log.is_reply is True
    assert info.nb_forward + info.nb_reply >= 3


def test_search_results_not_empty_for_pagination(contact_data):
    _, alias, *_ = contact_data
    assert len(get_contact_infos(alias, page=1)) > 0
    assert len(get_contact_infos(alias, query="alice")) == len(NAMED)


def test_counts_and_latest_log(contact_data):
    user, alias, _, _, contacts = contact_data
    infos = {
        i.contact.id: i for i in get_contact_infos(alias, contact_id=contacts[6].id)
    }
    info = infos[contacts[6].id]
    # i=6: forward + reply + blocked(6%3==0)
    assert (info.nb_forward, info.nb_reply) == (1, 1)
    assert info.latest_email_log.is_reply is True
    assert info.latest_email_log.created_at == contacts[6].created_at.shift(minutes=20)


def test_contact_without_logs(contact_data):
    _, alias, _, _, contacts = contact_data
    infos = get_contact_infos(alias, contact_id=contacts[4].id)
    assert len(infos) == 1
    assert infos[0].latest_email_log is None
    assert (infos[0].nb_forward, infos[0].nb_reply) == (0, 0)


def test_no_contacts_from_other_aliases(contact_data):
    _, alias, *_ = contact_data
    for query in ("", "alice", "example1"):
        for page in (0, 1, 2):
            for info in get_contact_infos(alias, page=page, query=query):
                assert info.contact.alias_id == alias.id
                if info.latest_email_log:
                    assert info.latest_email_log.contact_id == info.contact.id


def test_contact_id_filter(contact_data):
    _, alias, other_alias, foreign_alias, contacts = contact_data
    infos = get_contact_infos(alias, contact_id=contacts[1].id)
    assert [i.contact.id for i in infos] == [contacts[1].id]
    for other in (other_alias, foreign_alias):
        foreign = Contact.filter_by(alias_id=other.id).first()
        assert get_contact_infos(alias, contact_id=foreign.id) == []


def test_view_pagination_and_highlight(flask_client, contact_data):
    user, alias, _, _, contacts = contact_data
    login(flask_client, user)
    url = url_for("dashboard.alias_contact_manager", alias_id=alias.id)
    r = flask_client.get(url, query_string={"highlight_contact_id": contacts[0].id})
    assert r.status_code == 200
    assert contacts[0].website_email.encode() in r.data
    assert b"Contact navigation" in r.data  # more than PAGE_LIMIT contacts

    r = flask_client.get(url, query_string={"query": "c1@", "page": 0})
    assert r.status_code == 200
    assert b"Contact navigation" in r.data  # count ignores the search, as before
    assert b"query=c1" in r.data


@pytest.mark.parametrize("page", [-1, 10**30, "invalid"])
def test_invalid_page_falls_back_to_first_page(flask_client, page):
    user = login(flask_client)
    alias = Alias.filter_by(user_id=user.id).first()
    _make_contact(user, alias, "visible@example.com", arrow.utcnow())
    Session.commit()
    url = url_for("dashboard.alias_contact_manager", alias_id=alias.id)
    response = flask_client.get(url, query_string={"page": page})
    assert response.status_code == 200
    assert b"visible@example.com" in response.data


def test_view_no_pagination_for_few_contacts(flask_client):
    user = login(flask_client)
    alias = Alias.filter(Alias.user_id == user.id).first()
    assert alias is not None
    _make_contact(user, alias, "only@example.com", arrow.utcnow())
    Session.commit()
    url = url_for("dashboard.alias_contact_manager", alias_id=alias.id)
    r = flask_client.get(url)
    assert r.status_code == 200
    assert b"Contact navigation" not in r.data
    r = flask_client.get(url, query_string={"page": 1})
    assert r.status_code == 200
    assert b"Contact navigation" in r.data


def test_create_contact_rate_limited(flask_client, monkeypatch):
    monkeypatch.setattr(config, "CONTACT_CREATION_LIMIT", "3/day")
    config.DISABLE_RATE_LIMIT = False
    user = login(flask_client)
    alias = Alias.filter(Alias.user_id == user.id).first()
    url = url_for("dashboard.alias_contact_manager", alias_id=alias.id)

    def post(form_name: str, **extra):
        r = flask_client.post(
            url, data={"form-name": form_name, **extra}, follow_redirects=True
        )
        fix_rate_limit_after_request()
        return r

    for _ in range(3):
        assert post("create", email=random_email()).status_code == 200
    assert post("create", email=random_email()).status_code == 429

    # Other requests are not limited
    assert post("search", query="a").status_code != 429
    r = flask_client.get(url)
    fix_rate_limit_after_request()
    assert r.status_code != 429

    # The budget is shared with the API
    api_key = ApiKey.create(user.id, "for test", commit=True)
    r = flask_client.post(
        url_for("api.create_contact_route", alias_id=alias.id),
        headers={"Authentication": api_key.code},
        json={"contact": random_email()},
    )
    fix_rate_limit_after_request()
    assert r.status_code == 429
