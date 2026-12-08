"""Sharing & collaboration storage mixin: profiles, friendships, resource shares."""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import desc, func, or_
from sqlalchemy.exc import IntegrityError

from ...database import Friendship as FriendshipORM
from ...database import ResourceShare as ResourceShareORM
from ...database import UserProfile as UserProfileORM
from ...lib.clock import utc_now
from ...models import FriendshipResponse as FriendshipDTO
from ...models import ResourceShareResponse as ResourceShareDTO
from ...models import UserProfileResponse as UserProfileDTO


def _friend_pair_key(user_a: str, user_b: str) -> str:
    low, high = sorted((user_a, user_b))
    return f"{low}|{high}"


class SharingStorageMixin:
    """User profiles, friendships, and resource sharing operations."""

    def list_user_profiles_since(self, since: datetime) -> list[dict]:
        """Minimal profile list for the daily new-user digest."""
        with self._session_scope() as session:
            rows = (
                session.query(UserProfileORM)
                .filter(UserProfileORM.created_at >= since)
                .order_by(UserProfileORM.created_at)
                .all()
            )
            return [
                {
                    "user_id": row.user_id,
                    "display_name": row.display_name,
                    "username": row.username,
                    "email": row.email,
                }
                for row in rows
            ]

    # -----------------------------------------------------------------------
    # Profiles
    # -----------------------------------------------------------------------

    def create_user_profile(
        self,
        user_id: str,
        display_name: str,
        email: str | None = None,
        avatar_url: str | None = None,
        username: str | None = None,
    ) -> UserProfileDTO:
        with self._session_scope() as session:
            now = utc_now()
            profile_id = str(uuid4())
            db_profile = UserProfileORM(
                id=profile_id,
                user_id=user_id,
                display_name=display_name,
                username=username,
                email=email,
                avatar_url=avatar_url,
                discoverable=True,
                created_at=now,
                updated_at=now,
            )
            session.add(db_profile)
            session.flush()
            return self._profile_to_dto(db_profile)

    def get_user_profile(self, user_id: str) -> UserProfileDTO | None:
        with self._session_scope() as session:
            p = (
                session.query(UserProfileORM)
                .filter(UserProfileORM.user_id == user_id)
                .one_or_none()
            )
            return self._profile_to_dto(p) if p else None

    def update_user_profile(
        self,
        user_id: str,
        *,
        display_name: str | None = None,
        username: str | None = ...,  # type: ignore[assignment]
        bio: str | None = ...,  # type: ignore[assignment]
        discoverable: bool | None = None,
    ) -> UserProfileDTO | None:
        with self._session_scope() as session:
            p = (
                session.query(UserProfileORM)
                .filter(UserProfileORM.user_id == user_id)
                .one_or_none()
            )
            if not p:
                return None
            if display_name is not None:
                p.display_name = display_name
            if username is not ...:
                p.username = username
            if bio is not ...:
                p.bio = bio
            if discoverable is not None:
                p.discoverable = discoverable
            p.updated_at = utc_now()
            session.flush()
            return self._profile_to_dto(p)

    def update_user_profile_avatar(
        self,
        user_id: str,
        avatar_storage_key: str | None,
    ) -> UserProfileDTO | None:
        with self._session_scope() as session:
            p = (
                session.query(UserProfileORM)
                .filter(UserProfileORM.user_id == user_id)
                .one_or_none()
            )
            if not p:
                return None
            p.avatar_storage_key = avatar_storage_key
            p.updated_at = utc_now()
            session.flush()
            return self._profile_to_dto(p)

    def get_username_exists(self, username: str) -> bool:
        with self._session_scope() as session:
            return (
                session.query(UserProfileORM)
                .filter(func.lower(UserProfileORM.username) == username.lower())
                .count()
                > 0
            )

    def search_user_profiles(
        self, query: str, *, limit: int = 20, exclude_user_id: str | None = None
    ) -> list[UserProfileDTO]:
        with self._session_scope() as session:
            like = f"%{query}%"
            q = session.query(UserProfileORM).filter(
                UserProfileORM.discoverable.is_(True),
                or_(
                    UserProfileORM.display_name.ilike(like),
                    UserProfileORM.email.ilike(like),
                    UserProfileORM.username.ilike(like),
                ),
            )
            if exclude_user_id:
                q = q.filter(UserProfileORM.user_id != exclude_user_id)
            results = q.limit(max(limit, 1)).all()
            return [self._profile_to_dto(p) for p in results]

    def get_user_profiles_batch(self, user_ids: list[str]) -> dict[str, UserProfileDTO]:
        if not user_ids:
            return {}
        with self._session_scope() as session:
            profiles = (
                session.query(UserProfileORM).filter(UserProfileORM.user_id.in_(user_ids)).all()
            )
            return {p.user_id: self._profile_to_dto(p) for p in profiles}

    @staticmethod
    def _profile_to_dto(p: UserProfileORM) -> UserProfileDTO:
        return UserProfileDTO(
            id=p.id,
            user_id=p.user_id,
            display_name=p.display_name,
            username=p.username,
            email=p.email,
            avatar_url=p.avatar_url,
            avatar_storage_key=p.avatar_storage_key,
            bio=p.bio,
            discoverable=p.discoverable,
            created_at=p.created_at,
            updated_at=p.updated_at,
        )

    # -----------------------------------------------------------------------
    # Friendships
    # -----------------------------------------------------------------------

    def create_friendship(self, requester_id: str, addressee_id: str) -> FriendshipDTO:
        pair_key = _friend_pair_key(requester_id, addressee_id)
        with self._session_scope() as session:
            now = utc_now()
            existing = (
                session.query(FriendshipORM)
                .filter(FriendshipORM.pair_key == pair_key)
                .one_or_none()
            )
            if existing:
                # Re-request after decline/revoke reactivates the same row
                # instead of violating the unique pair constraint.
                if existing.status not in ("accepted", "pending"):
                    existing.requester_id = requester_id
                    existing.addressee_id = addressee_id
                    existing.status = "pending"
                    existing.updated_at = now
                    session.flush()
                return self._friendship_to_dto(existing)

            friendship = FriendshipORM(
                id=str(uuid4()),
                requester_id=requester_id,
                addressee_id=addressee_id,
                pair_key=pair_key,
                status="pending",
                created_at=now,
                updated_at=now,
            )
            try:
                with session.begin_nested():
                    session.add(friendship)
                    session.flush()
            except IntegrityError:
                friendship = (
                    session.query(FriendshipORM).filter(FriendshipORM.pair_key == pair_key).one()
                )
            return self._friendship_to_dto(friendship)

    def get_friendship(self, friendship_id: str) -> FriendshipDTO | None:
        with self._session_scope() as session:
            f = session.query(FriendshipORM).filter(FriendshipORM.id == friendship_id).one_or_none()
            return self._friendship_to_dto(f) if f else None

    def get_friendship_between(self, user_a: str, user_b: str) -> FriendshipDTO | None:
        with self._session_scope() as session:
            f = (
                session.query(FriendshipORM)
                .filter(FriendshipORM.pair_key == _friend_pair_key(user_a, user_b))
                .one_or_none()
            )
            return self._friendship_to_dto(f) if f else None

    def update_friendship_status(self, friendship_id: str, status: str) -> FriendshipDTO | None:
        with self._session_scope() as session:
            f = session.query(FriendshipORM).filter(FriendshipORM.id == friendship_id).one_or_none()
            if not f:
                return None
            f.status = status
            f.updated_at = utc_now()
            session.flush()
            return self._friendship_to_dto(f)

    def list_friends(
        self, user_id: str, *, limit: int | None = None, offset: int = 0
    ) -> tuple[list[FriendshipDTO], bool]:
        """Accepted friends. Returns (page, has_more); omit limit for all."""
        with self._session_scope() as session:
            query = (
                session.query(FriendshipORM)
                .filter(
                    FriendshipORM.status == "accepted",
                    or_(
                        FriendshipORM.requester_id == user_id,
                        FriendshipORM.addressee_id == user_id,
                    ),
                )
                .order_by(desc(FriendshipORM.updated_at))
            )
            if offset:
                query = query.offset(offset)
            if limit is not None:
                query = query.limit(limit + 1)
            rows = query.all()
            has_more = limit is not None and len(rows) > limit
            page = rows[:limit] if limit is not None else rows
            return [self._friendship_to_dto(f) for f in page], has_more

    def list_pending_requests(
        self, user_id: str, *, limit: int | None = None, offset: int = 0
    ) -> tuple[list[FriendshipDTO], bool]:
        with self._session_scope() as session:
            query = (
                session.query(FriendshipORM)
                .filter(
                    FriendshipORM.addressee_id == user_id,
                    FriendshipORM.status == "pending",
                )
                .order_by(desc(FriendshipORM.created_at))
            )
            if offset:
                query = query.offset(offset)
            if limit is not None:
                query = query.limit(limit + 1)
            rows = query.all()
            has_more = limit is not None and len(rows) > limit
            page = rows[:limit] if limit is not None else rows
            return [self._friendship_to_dto(f) for f in page], has_more

    def list_sent_requests(
        self, user_id: str, *, limit: int | None = None, offset: int = 0
    ) -> tuple[list[FriendshipDTO], bool]:
        with self._session_scope() as session:
            query = (
                session.query(FriendshipORM)
                .filter(
                    FriendshipORM.requester_id == user_id,
                    FriendshipORM.status == "pending",
                )
                .order_by(desc(FriendshipORM.created_at))
            )
            if offset:
                query = query.offset(offset)
            if limit is not None:
                query = query.limit(limit + 1)
            rows = query.all()
            has_more = limit is not None and len(rows) > limit
            page = rows[:limit] if limit is not None else rows
            return [self._friendship_to_dto(f) for f in page], has_more

    def are_friends(self, user_a: str, user_b: str) -> bool:
        with self._session_scope() as session:
            f = (
                session.query(FriendshipORM)
                .filter(
                    FriendshipORM.status == "accepted",
                    FriendshipORM.pair_key == _friend_pair_key(user_a, user_b),
                )
                .one_or_none()
            )
            return f is not None

    def remove_friend_with_revoked_shares(self, user_id: str, friendship_id: str) -> bool:
        """Delete a friendship and revoke the shares between the two people.

        One transaction: revoking shares then losing the delete would leave a
        removed friend still holding access (rule 12).
        """
        with self._session_scope() as session:
            friendship = (
                session.query(FriendshipORM)
                .filter(FriendshipORM.id == friendship_id)
                .one_or_none()
            )
            if not friendship:
                return False
            other_id = (
                friendship.addressee_id
                if friendship.requester_id == user_id
                else friendship.requester_id
            )
            shares = (
                session.query(ResourceShareORM)
                .filter(
                    or_(
                        (ResourceShareORM.owner_id == user_id)
                        & (ResourceShareORM.shared_with_id == other_id),
                        (ResourceShareORM.owner_id == other_id)
                        & (ResourceShareORM.shared_with_id == user_id),
                    )
                )
                .all()
            )
            now = utc_now()
            for share in shares:
                share.status = "revoked"
                share.updated_at = now
            session.delete(friendship)
            return True

    def delete_friendship(self, friendship_id: str) -> bool:
        with self._session_scope() as session:
            f = session.query(FriendshipORM).filter(FriendshipORM.id == friendship_id).one_or_none()
            if not f:
                return False
            session.delete(f)
            return True

    @staticmethod
    def _friendship_to_dto(f: FriendshipORM) -> FriendshipDTO:
        return FriendshipDTO(
            id=f.id,
            requester_id=f.requester_id,
            addressee_id=f.addressee_id,
            status=f.status,
            created_at=f.created_at,
            updated_at=f.updated_at,
        )

    # -----------------------------------------------------------------------
    # Resource shares
    # -----------------------------------------------------------------------

    def create_resource_share(
        self,
        owner_id: str,
        shared_with_id: str,
        resource_type: str,
        permission: str = "view",
        resource_id: str | None = None,
    ) -> ResourceShareDTO:
        resource_key = resource_id or ""
        with self._session_scope() as session:
            now = utc_now()
            existing = (
                session.query(ResourceShareORM)
                .filter(
                    ResourceShareORM.owner_id == owner_id,
                    ResourceShareORM.shared_with_id == shared_with_id,
                    ResourceShareORM.resource_type == resource_type,
                    ResourceShareORM.resource_key == resource_key,
                )
                .one_or_none()
            )
            if existing:
                # Re-share after revoke/decline reactivates the existing row.
                if existing.status not in ("accepted", "pending"):
                    existing.status = "pending"
                    existing.permission = permission
                    existing.resource_id = resource_id
                    existing.updated_at = now
                    session.flush()
                return self._share_to_dto(existing)

            share = ResourceShareORM(
                id=str(uuid4()),
                owner_id=owner_id,
                shared_with_id=shared_with_id,
                resource_type=resource_type,
                resource_id=resource_id,
                resource_key=resource_key,
                permission=permission,
                status="pending",
                created_at=now,
                updated_at=now,
            )
            try:
                with session.begin_nested():
                    session.add(share)
                    session.flush()
            except IntegrityError:
                share = (
                    session.query(ResourceShareORM)
                    .filter(
                        ResourceShareORM.owner_id == owner_id,
                        ResourceShareORM.shared_with_id == shared_with_id,
                        ResourceShareORM.resource_type == resource_type,
                        ResourceShareORM.resource_key == resource_key,
                    )
                    .one()
                )
            return self._share_to_dto(share)

    def get_resource_share(self, share_id: str) -> ResourceShareDTO | None:
        with self._session_scope() as session:
            s = (
                session.query(ResourceShareORM)
                .filter(ResourceShareORM.id == share_id)
                .one_or_none()
            )
            return self._share_to_dto(s) if s else None

    def update_share_status(self, share_id: str, status: str) -> ResourceShareDTO | None:
        with self._session_scope() as session:
            s = (
                session.query(ResourceShareORM)
                .filter(ResourceShareORM.id == share_id)
                .one_or_none()
            )
            if not s:
                return None
            s.status = status
            s.updated_at = utc_now()
            session.flush()
            return self._share_to_dto(s)

    def list_shares_as_owner(
        self, owner_id: str, *, limit: int | None = None, offset: int = 0
    ) -> tuple[list[ResourceShareDTO], bool]:
        with self._session_scope() as session:
            query = (
                session.query(ResourceShareORM)
                .filter(ResourceShareORM.owner_id == owner_id)
                .order_by(desc(ResourceShareORM.created_at))
            )
            if offset:
                query = query.offset(offset)
            if limit is not None:
                query = query.limit(limit + 1)
            rows = query.all()
            has_more = limit is not None and len(rows) > limit
            page = rows[:limit] if limit is not None else rows
            return [self._share_to_dto(s) for s in page], has_more

    def list_shares_as_recipient(
        self,
        user_id: str,
        *,
        status: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> tuple[list[ResourceShareDTO], bool]:
        with self._session_scope() as session:
            q = session.query(ResourceShareORM).filter(ResourceShareORM.shared_with_id == user_id)
            if status:
                q = q.filter(ResourceShareORM.status == status)
            q = q.order_by(desc(ResourceShareORM.created_at))
            if offset:
                q = q.offset(offset)
            if limit is not None:
                q = q.limit(limit + 1)
            rows = q.all()
            has_more = limit is not None and len(rows) > limit
            page = rows[:limit] if limit is not None else rows
            return [self._share_to_dto(s) for s in page], has_more

    def get_share_between(
        self,
        owner_id: str,
        shared_with_id: str,
        resource_type: str,
        resource_id: str | None = None,
    ) -> ResourceShareDTO | None:
        resource_key = resource_id or ""
        with self._session_scope() as session:
            s = (
                session.query(ResourceShareORM)
                .filter(
                    ResourceShareORM.owner_id == owner_id,
                    ResourceShareORM.shared_with_id == shared_with_id,
                    ResourceShareORM.resource_type == resource_type,
                    ResourceShareORM.resource_key == resource_key,
                )
                .one_or_none()
            )
            return self._share_to_dto(s) if s else None

    def has_access(
        self,
        viewer_id: str,
        owner_id: str,
        resource_type: str,
        min_permission: str = "view",
        resource_id: str | None = None,
    ) -> bool:
        if viewer_id == owner_id:
            return True
        allowed = ["view", "edit"] if min_permission == "view" else ["edit"]
        resource_key = resource_id or ""
        with self._session_scope() as session:
            s = (
                session.query(ResourceShareORM)
                .filter(
                    ResourceShareORM.owner_id == owner_id,
                    ResourceShareORM.shared_with_id == viewer_id,
                    ResourceShareORM.resource_type == resource_type,
                    ResourceShareORM.resource_key == resource_key,
                    ResourceShareORM.status == "accepted",
                    ResourceShareORM.permission.in_(allowed),
                )
                .one_or_none()
            )
            return s is not None

    def get_calendar_member_ids(self, owner_id: str) -> list[str]:
        """Return whose meals may appear on a shared calendar.

        Meals added through a shared calendar are saved under the calendar
        owner (``routes/meals.py``), so only the owner belongs here. Including
        editors would expose their private meal history to every viewer.
        """
        return [owner_id]

    def revoke_shares_between(self, user_a: str, user_b: str) -> int:
        with self._session_scope() as session:
            shares = (
                session.query(ResourceShareORM)
                .filter(
                    or_(
                        (ResourceShareORM.owner_id == user_a)
                        & (ResourceShareORM.shared_with_id == user_b),
                        (ResourceShareORM.owner_id == user_b)
                        & (ResourceShareORM.shared_with_id == user_a),
                    )
                )
                .all()
            )
            count = 0
            for s in shares:
                s.status = "revoked"
                s.updated_at = utc_now()
                count += 1
            return count

    @staticmethod
    def _share_to_dto(s: ResourceShareORM) -> ResourceShareDTO:
        return ResourceShareDTO(
            id=s.id,
            owner_id=s.owner_id,
            shared_with_id=s.shared_with_id,
            resource_type=s.resource_type,
            resource_id=s.resource_id,
            permission=s.permission,
            status=s.status,
            created_at=s.created_at,
            updated_at=s.updated_at,
        )
