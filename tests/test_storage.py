"""Retour arrière du stockage après une tentative d'effacement."""

import datetime as dt

from botocore.exceptions import ClientError

from phoenix_dr import storage

START = dt.datetime(2026, 12, 29, 12, 0, tzinfo=dt.UTC)


def version(key, minute, identifier, *, deleted=False, latest=False):
    return {
        "Key": key,
        "VersionId": identifier,
        "LastModified": START + dt.timedelta(minutes=minute),
        "Deleted": deleted,
        "IsLatest": latest,
    }


def plan(*versions):
    return storage.plan_rewind(list(versions), START + dt.timedelta(minutes=5))


def test_deleted_object_is_undeleted():
    assert plan(version("a", 1, "v1"), version("a", 6, "m1", deleted=True, latest=True)) == [("undelete", "a", "m1")]


def test_every_marker_added_after_the_attack_is_removed():
    actions = plan(
        version("a", 1, "v1"), version("a", 6, "m1", deleted=True), version("a", 7, "m2", deleted=True, latest=True)
    )
    assert sorted(actions) == [("undelete", "a", "m1"), ("undelete", "a", "m2")]


def test_overwritten_object_gets_its_previous_content_back():
    assert plan(version("a", 1, "v1"), version("a", 2, "v2"), version("a", 6, "v3", latest=True)) == [
        ("restore", "a", "v2")
    ]


def test_untouched_new_and_already_deleted_objects_are_left_alone():
    assert plan(version("intact", 1, "v1", latest=True)) == []
    assert plan(version("nouveau", 6, "v1", latest=True)) == []
    assert plan(version("ancien", 1, "v1"), version("ancien", 2, "m1", deleted=True, latest=True)) == []


def test_refusal_is_detected_for_single_and_batch_calls():
    def denied():
        raise ClientError({"Error": {"Code": "AccessDenied"}}, "DeleteObject")

    assert storage.refused(denied) == "AccessDenied"
    assert storage.refused(lambda: {"Errors": [{"Code": "AccessDenied"}]}) == "AccessDenied"
    assert storage.refused(lambda: {"Deleted": [{"Key": "a"}]}) is None
