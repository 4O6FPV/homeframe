"""People records and their image files.

Two stores in one, because they have to stay in step: the JSON record says a
person has a photo, and the bytes live on disk beside it. Splitting them across
two call sites is how you end up with a record pointing at a file that is not
there — which renders as a broken image on a wall, forever, because nothing
ever re-checks.

So every write goes through here and the file is the *first* thing written and
the *last* thing deleted. A crash between the two leaves an orphan file, which
is invisible and costs 80KB; the other ordering leaves a record promising a
picture that does not exist, which is visible and permanent.
"""

from __future__ import annotations

from pathlib import Path

from homeframe.core.logging import get_logger
from homeframe.models.person import (
    ALLOWED_IMAGE_TYPES,
    PERSON_COLLECTION,
    PERSON_SCHEMA_VERSION,
    Person,
    PersonPhoto,
    PhotoCrop,
    utcnow_iso,
)
from homeframe.storage.json_store import Edit, JsonStore, RecordNotFound, StorageError

log = get_logger(__name__)


class PeopleStore:
    def __init__(self, store: JsonStore, media_dir: Path) -> None:
        self._records = store.collection(
            PERSON_COLLECTION, current_version=PERSON_SCHEMA_VERSION
        )
        self._media = media_dir
        self._media.mkdir(parents=True, exist_ok=True)

    # --- records -----------------------------------------------------------

    def everyone(self) -> list[Person]:
        """Every record, pets included: for the backup and for choosing a new id."""
        return [Person.model_validate(record) for record in self._records.list_all()]

    def list(self) -> list[Person]:
        """The people. A pet (#157) is a record here and not a person: it has
        no presence, no sign-in and no chores, so nothing that lists the
        household meets one."""
        return [person for person in self.everyone() if person.pet is None]

    def pets(self) -> list[Person]:
        return sorted((person for person in self.everyone() if person.pet is not None),
                      key=lambda pet: (pet.display_name or pet.id).lower())

    def get(self, person_id: str) -> Person | None:
        try:
            return Person.model_validate(self._records.get(person_id))
        except (RecordNotFound, StorageError):
            return None

    def save(self, person: Person, *, edit: Edit | None = None) -> Person:
        record = self._records.put(person.id, person.model_dump(mode="json"), edit=edit)
        person.revision = record["revision"]
        return person

    def delete(self, person_id: str) -> None:
        """Forget a person entirely — record and picture."""
        person = self.get(person_id)
        if person is not None and person.photo is not None:
            self._remove_file(person_id, person.photo.content_type)
        try:
            self._records.delete(person_id)
        except (RecordNotFound, StorageError):
            pass

    # --- the picture -------------------------------------------------------

    def photo_path(self, person_id: str, content_type: str) -> Path:
        suffix = ALLOWED_IMAGE_TYPES[content_type]
        return self._media / f"{person_id}{suffix}"

    def read_photo(self, person: Person) -> bytes | None:
        if person.photo is None:
            return None
        path = self.photo_path(person.id, person.photo.content_type)
        try:
            return path.read_bytes()
        except OSError:
            # The record says there is a picture and there is not. Say so once,
            # loudly, rather than serving an empty body that renders as a
            # broken image with no explanation anywhere.
            log.warning(
                "person_photo_missing", person_id=person.id, path=str(path)
            )
            return None

    def set_photo(self, person: Person, data: bytes, content_type: str) -> Person:
        """Replace a person's picture. Bytes first, record second."""
        # A format change leaves the previous file behind under its own
        # extension, so it goes before the new one is written.
        if person.photo is not None and person.photo.content_type != content_type:
            self._remove_file(person.id, person.photo.content_type)

        path = self.photo_path(person.id, content_type)
        # Written whole and moved into place: a panel fetching mid-write would
        # otherwise get a truncated JPEG and cache it.
        temp = path.with_suffix(path.suffix + ".part")
        temp.write_bytes(data)
        temp.replace(path)

        person.photo = PersonPhoto(
            content_type=content_type,
            size_bytes=len(data),
            uploaded_at=utcnow_iso(),
            revision=(person.photo.revision + 1) if person.photo else 1,
        )
        return self.save(person)

    def clear_photo(self, person: Person) -> Person:
        """Remove the picture but keep the person and their framing."""
        if person.photo is not None:
            self._remove_file(person.id, person.photo.content_type)
        person.photo = None
        return self.save(person)

    def set_crop(self, person: Person, crop: PhotoCrop) -> Person:
        person.crop = crop
        return self.save(person)

    def _remove_file(self, person_id: str, content_type: str) -> None:
        try:
            self.photo_path(person_id, content_type).unlink(missing_ok=True)
        except OSError as error:
            log.warning("person_photo_unlink_failed", person_id=person_id, error=str(error))
