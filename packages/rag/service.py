"""引用问答：检索命中后拼答案；有 LLM 适配器则生成，否则降级为摘录+引用。"""

from __future__ import annotations

from typing import Any, Protocol

from sqlalchemy.orm import Session

from common.platform_models import AgentMessage, AgentSession
from retrieve.service import RetrieveService


class LlmAdapter(Protocol):
    def complete(self, prompt: str) -> str: ...


class NullLlm:
    def complete(self, prompt: str) -> str:
        raise RuntimeError("no llm")


class RagService:
    def __init__(self, session: Session, llm: LlmAdapter | None = None):
        self.session = session
        self.retrieve = RetrieveService(session)
        self.llm = llm

    def answer(
        self,
        question: str,
        *,
        kb_id: int | None = None,
        limit: int = 5,
        session_id: int | None = None,
        actor: str = "user",
    ) -> dict[str, Any]:
        hits = self.retrieve.search(question, kb_id=kb_id, limit=limit)
        citations = [h["citation"] | {"content_preview": h["content"][:180], "score": h["score"]} for h in hits]

        mode = "extractive"
        if hits and self.llm is not None:
            try:
                ctx = "\n\n".join(f"[{i+1}] {h['content']}" for i, h in enumerate(hits))
                prompt = (
                    f"根据下列资料回答问题，并在句末标注引用编号。\n"
                    f"问题：{question}\n资料：\n{ctx}\n答案："
                )
                text = self.llm.complete(prompt)
                mode = "generative"
            except Exception:  # noqa: BLE001
                text = self._extractive(question, hits)
                mode = "extractive"
        else:
            text = self._extractive(question, hits)

        sid = session_id
        if sid is None:
            sess = AgentSession(
                kb_id=kb_id, title=question[:40] or "问答", mode="rag", created_by=actor
            )
            self.session.add(sess)
            self.session.flush()
            sid = sess.id
        self.session.add(
            AgentMessage(session_id=sid, role="user", content=question, citations=[])
        )
        self.session.add(
            AgentMessage(
                session_id=sid,
                role="assistant",
                content=text,
                citations=citations,
            )
        )
        self.session.flush()
        return {
            "session_id": sid,
            "answer": text,
            "mode": mode,
            "citations": citations,
            "hits": hits,
        }

    def create_session(self, *, kb_id: int | None, title: str, mode: str, actor: str) -> AgentSession:
        sess = AgentSession(kb_id=kb_id, title=title, mode=mode, created_by=actor)
        self.session.add(sess)
        self.session.flush()
        return sess

    def list_sessions(self, limit: int = 30) -> list[AgentSession]:
        return list(
            self.session.query(AgentSession).order_by(AgentSession.id.desc()).limit(limit).all()
        )

    def list_messages(self, session_id: int) -> list[AgentMessage]:
        return list(
            self.session.query(AgentMessage)
            .filter_by(session_id=session_id)
            .order_by(AgentMessage.id)
            .all()
        )

    @staticmethod
    def _extractive(question: str, hits: list[dict]) -> str:
        if not hits:
            return f"未检索到与「{question}」相关的知识片段。请确认库内已入库文档。"
        lines = [f"根据知识库检索（无大模型时降级为摘录），与「{question}」相关的依据如下：", ""]
        for i, h in enumerate(hits, 1):
            cite = h["citation"]
            title = cite.get("document_title") or cite.get("filename") or "文档"
            lines.append(f"{i}. 〔{title}〕 chunk#{cite['chunk_id']}: {h['content'][:220]}")
        lines.append("")
        lines.append("请核对引用片段后再作结论。")
        return "\n".join(lines)
