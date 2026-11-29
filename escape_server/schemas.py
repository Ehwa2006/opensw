"""클라이언트 -> 서버 이벤트 payload 정의. 잘못된 payload 는 여기서 걸러진다."""
from pydantic import BaseModel, Field


class StartGame(BaseModel):
    scenario_id: str = "study_room"
    player_name: str = Field(default="player", max_length=32)


class ResumeGame(BaseModel):
    session_id: str


class Interact(BaseModel):
    object_id: str


class UseItem(BaseModel):
    item_id: str
    target_id: str  # 아이템을 사용할 오브젝트 id


class SubmitAnswer(BaseModel):
    puzzle_id: str
    answer: str = Field(max_length=64)
