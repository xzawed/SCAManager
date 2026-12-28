"""통합 시험의 등록된 저장소 — 소유자가 GitHub 에 로그인해 둔 저장소만 분석된다.
A registered repo for integration tests: only a repo whose owner has logged in is analyzed.
"""
from src.models.repository import Repository
from src.models.user import User


def registered(make_session, full_name: str) -> str:
    """토큰이 있는 소유자의 저장소로 등록하고 이름을 돌려준다. / Register it for a logged-in owner; returns the name."""
    with make_session() as db:
        owner = db.query(User).filter_by(github_id="77").first()
        if owner is None:
            owner = User(github_id="77", github_login="own", email="own@x.test", display_name="Own",
                         github_access_token="gho_owner")
            db.add(owner)
            db.flush()
        db.add(Repository(full_name=full_name, user_id=owner.id))
        db.commit()
    return full_name
