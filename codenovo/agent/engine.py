"""唯一的、与 provider 无关的外层 agent 循环。"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from typing import Any, Callable, Iterable, Mapping, Sequence, cast

from .actions import (
    ANNOUNCED_CELL_WITHHOLD_AFTER,
    RUN_CELL_NAME,
    CodeCell,
    NativeToolCall,
    announced_cell_note,
    route_action,
    run_cell_tool_spec,
    tool_only_streak_note,
    unexecuted_cell_note,
    user_cell_note,
)
from .events import (
    ActionRouted,
    OutcomeProduced,
    ReplyReceived,
    RunFinished,
    RunStarted,
    TextDelta,
    TurnStarted,
)
from .models import (
    EngineResult,
    EngineStep,
    ExecutionOutcome,
    ModelReply,
    RunState,
    interrupted_outcome,
)
from .ports import (
    ActionExecutor,
    CancellationPort,
    CompletionPort,
    ContextPolicy,
    EventSink,
    IdentityReplyInterceptor,
    ModelPort,
    NeverCancelled,
    NoCompletion,
    NullEventSink,
    PassthroughContext,
    ReplyInterceptor,
)
from .progress_circuit import (
    NO_PROGRESS_STOP_REASON,
    ProgressCircuit,
    attach_convergence_note,
    attach_progress_circuit,
    circuit_from_state,
)
from .recovery import recovery_message


def _detach_tool_spec(spec: Any) -> Mapping[str, Any]:
    """把 ToolSpec 之类的值规整成普通字典，且不导入工具目录模块。"""

    if isinstance(spec, Mapping):
        value = deepcopy(dict(spec))
    else:
        try:
            value = {
                "name": getattr(spec, "name"),
                "description": getattr(spec, "description"),
                "input_schema": getattr(spec, "input_schema"),
                "strict": getattr(spec, "strict", False),
            }
        except AttributeError as exc:
            raise TypeError(
                "tool schema must be a mapping or ToolSpec-like value"
            ) from exc
        value = deepcopy(value)
    if not isinstance(value.get("name"), str) or not value["name"].strip():
        raise TypeError("tool schema name must be a non-empty string")
    if not isinstance(value.get("description"), str):
        raise TypeError("tool schema description must be a string")
    if not isinstance(value.get("input_schema"), Mapping):
        raise TypeError("tool schema input_schema must be a mapping")
    value["input_schema"] = deepcopy(dict(value["input_schema"]))
    value["strict"] = bool(value.get("strict", False))
    return value


class AgentEngine:
    """统筹上下文、模型、路由、执行与终止状态。"""

    def __init__(
        self,
        model: ModelPort,
        executor: ActionExecutor,
        *,
        context_policy: ContextPolicy | None = None,
        event_sink: EventSink | None = None,
        cancellation: CancellationPort | None = None,
        completion: CompletionPort | None = None,
        reply_interceptor: ReplyInterceptor | None = None,
        tool_schema_provider: Callable[[RunState], Sequence[Any]] | None = None,
        max_turns: int = 32,
    ) -> None:
        if max_turns < 0:
            raise ValueError("max_turns must be non-negative")
        self.model = model
        self.executor = executor
        self.context_policy = context_policy or PassthroughContext()
        self.event_sink = event_sink or NullEventSink()
        self.cancellation = cancellation or NeverCancelled()
        self.completion = completion or NoCompletion()
        self.reply_interceptor = reply_interceptor or IdentityReplyInterceptor()
        self.tool_schema_provider = tool_schema_provider
        self.max_turns = max_turns

    def run(
        self,
        messages_or_state: RunState | Iterable[Mapping[str, Any]],
        *,
        max_turns: int | None = None,
    ) -> EngineResult:
        """一直推进回合，直到出现终止态（完成、取消、达到上限或无进展）。"""
        state = self._state(messages_or_state, max_turns)
        self.event_sink.emit(RunStarted(state.max_turns, len(state.messages)))
        while state.turn < state.max_turns:
            step = self.step(state)
            if step.terminal:
                return self._finish(
                    state,
                    step.completion,
                    step.stop_reason or "cancelled",
                    progress_reason=(
                        self._circuit(state).trip_reason
                        if step.stop_reason == NO_PROGRESS_STOP_REASON
                        else None
                    ),
                )
        return self._finish(state, None, "max_turns")

    def prepare_decision(self, state: RunState) -> tuple[Mapping[str, Any], ...]:
        """返回下一次策略调用将会收到的确切上下文。

        返回的消息是**脱离引擎状态**的字典副本。训练器可以对它们做分词或持久化，
        却无法借此改动引擎内部状态。把同一个元组再传给 :meth:`step`，就能避免
        上下文被准备两次。
        """

        prepared = tuple(
            deepcopy(dict(message)) for message in self.context_policy.prepare(state)
        )
        state.messages[:] = [deepcopy(dict(message)) for message in prepared]
        return prepared

    def prepare_tools(self, state: RunState) -> tuple[Mapping[str, Any], ...]:
        """返回脱离引擎状态的、与 provider 无关的工具声明，供外部策略使用。

        本地运行时可以注入它给内置模型的那套动态投影。轻量嵌入式场景也可以在
        executor 上暴露一个 ``policy_tools(messages)`` 方法。返回的声明都是副本，
        采样器无法改动正在使用的工具目录。

        有两种特殊形态：当引擎决定只给 ``run_cell``、其余工具全部扣留时，只返回
        ``run_cell``（见 :meth:`_tools_withheld`）；当 ``run_cell`` 处于常驻提供
        状态时，返回全部声明再加 ``run_cell``（见 :meth:`_run_cell_sticky`），
        这样外部策略采样到的内容与内置模型一致。
        """

        if self._tools_withheld(state):
            return (_detach_tool_spec(run_cell_tool_spec()),)
        provider = self.tool_schema_provider
        if provider is not None:
            raw = provider(state)
        else:
            fallback = getattr(self.executor, "policy_tools", None)
            if not callable(fallback):
                return ()
            raw = fallback(tuple(dict(message) for message in state.messages))
        tools = tuple(_detach_tool_spec(spec) for spec in (raw or ()))
        if tools and self._run_cell_sticky(state):
            # 与工具目录并列，而不是取代它（Web 计划模式下目录为空），
            # 这与 ``ChatModel`` 的做法一致。
            return (*tools, _detach_tool_spec(run_cell_tool_spec()))
        return tools

    def step(
        self,
        state: RunState,
        sampled_reply: ModelReply | Mapping[str, Any] | None = None,
        *,
        observation: Iterable[Mapping[str, Any]] | None = None,
        tools: Iterable[Mapping[str, Any]] | None = None,
    ) -> EngineStep:
        """用内置策略或外部策略执行一次决策。

        传入 ``sampled_reply`` 时不会调用模型。这就是白盒 RL 的边界：外部采样器
        可以把 token 级遥测塞进 ``ModelReply.extra``，而既有的执行／账本路径照旧
        负责路由、权限、内核与完成判定。
        """

        if state.turn >= state.max_turns:
            return EngineStep(
                state.turn,
                tuple(dict(m) for m in state.messages),
                None,
                None,
                None,
                stop_reason="max_turns",
            )
        if self.cancellation.cancelled():
            return EngineStep(
                state.turn,
                tuple(dict(m) for m in state.messages),
                None,
                None,
                None,
                stop_reason="cancelled",
            )
        completion = self.completion.completion()
        if completion is not None:
            return EngineStep(
                state.turn,
                tuple(dict(m) for m in state.messages),
                None,
                None,
                None,
                completion=completion,
                stop_reason="submitted",
            )
        circuit = self._circuit(state)
        if circuit.tripped:
            return EngineStep(
                state.turn,
                tuple(dict(m) for m in state.messages),
                None,
                None,
                None,
                stop_reason=NO_PROGRESS_STOP_REASON,
            )
        turn = state.turn
        self.event_sink.emit(TurnStarted(turn))
        prepared = tuple(
            dict(message)
            for message in (
                observation if observation is not None else self.prepare_decision(state)
            )
        )
        state.messages[:] = [dict(message) for message in prepared]
        decision_hook = getattr(self.event_sink, "propose", None)
        detailed_decision_hook = getattr(self.event_sink, "propose_with_tools", None)
        if callable(detailed_decision_hook):
            # 只有在需要记录工具的 sink 上才做投影；普通运行不必每回合都付这笔开销。
            prepared_tools = (
                self.prepare_tools(state)
                if tools is None
                else tuple(_detach_tool_spec(tool) for tool in tools)
            )
            detailed_decision_hook(turn, prepared, prepared_tools)
        elif callable(decision_hook):
            decision_hook(turn, prepared)

        def on_delta(text: str) -> None:
            self.event_sink.emit(TextDelta(text, turn))

        # 在调用前一次性定下：回复要按"这次调用到底提供了什么"来路由。
        run_cell_withheld = self._tools_withheld(state)
        run_cell_sticky = self._run_cell_sticky(state)
        run_cell_offered = run_cell_withheld or run_cell_sticky
        raw_reply = sampled_reply
        if raw_reply is None:
            # 两个关键字参数只在需要时才传，这样在本次改动之前写好的端口实现，
            # 在其余路径上仍然保持两参数调用。
            run_cell = (_detach_tool_spec(run_cell_tool_spec()),)
            if run_cell_withheld:
                raw_reply = self.model.complete(
                    state.messages, on_delta, only_tools=run_cell
                )
            elif run_cell_sticky:
                raw_reply = self.model.complete(
                    state.messages, on_delta, extra_tools=run_cell
                )
            else:
                raw_reply = self.model.complete(state.messages, on_delta)
        reply = self._reply(raw_reply)
        if reply.finish_reason == "cancelled":
            return EngineStep(turn, prepared, None, None, None, stop_reason="cancelled")
        intercepted = self.reply_interceptor.intercept(reply, state)
        if intercepted is not None:
            reply = self._reply(intercepted)
        state.last_reply = reply
        state.messages.append(dict(reply.assistant_message))
        self.event_sink.emit(ReplyReceived(reply, turn))
        action = route_action(
            reply.content, reply.tool_calls, run_cell_offered=run_cell_offered
        )
        state.last_action = action
        circuit.observe_routed_action(action, reply)
        circuit.observe_model_call(reply.usage)
        self.event_sink.emit(ActionRouted(action, turn))
        # 为嵌套执行的遥测提供稳定的关联键。这是运行时边界的元数据，
        # 不是额外的策略动作。
        decision_id = getattr(self.event_sink, "decision_id", None)
        if callable(decision_id):
            state.metadata["rl_decision_id"] = str(decision_id(turn))
            segment_id = getattr(self.event_sink, "segment_id", None)
            if callable(segment_id):
                state.metadata["rl_segment_id"] = segment_id(turn)
            owner_id = getattr(self.event_sink, "owner_id", None)
            if owner_id is not None:
                state.metadata["rl_owner_id"] = owner_id
        try:
            outcome = self.executor.execute(action, reply, state)
        except BaseException as exc:
            self._record_interrupted(exc, turn, state)
            raise
        if not isinstance(outcome, ExecutionOutcome):
            raise TypeError("executor must return ExecutionOutcome")
        # 在附加任何提示之前先观测：熔断器权衡的是工具自己的回答，
        # 而它的连续计数又决定要用哪一条提示。
        circuit.observe_execution(action, outcome)
        if isinstance(action, CodeCell) and action.tool_call is not None:
            outcome = self._answer_run_cell(outcome, action.tool_call)
        outcome = self._note_unexecuted_cell(
            outcome,
            (
                unexecuted_cell_note(reply.content, action)
                or announced_cell_note(
                    reply.content,
                    action,
                    circuit.announced_cell_streak,
                    run_cell_on_offer=self._run_cell_standing(state),
                )
                # 用户写了一个 cell，而回复却用工具作答。
                or user_cell_note(action, state.messages)
            )
            # 熔断器的第一阶段：先指出"重复了什么"，再因它停止回合。
            + circuit.reminder_note()
            # 具体提示已经把同一件事连原因说清了，所以连续计数的这一回合
            # 留给其中真正适用的那一条。
            or tool_only_streak_note(action, circuit.tool_only_streak),
        )
        # G-135：本回合的柔性预算提示，永不作为停止条件。
        outcome = attach_convergence_note(circuit, outcome)
        # 按"已附加提示的结果"计数，这也正是账本记录的内容，
        # 因此重建的熔断器会数出同样的回复。
        circuit.observe_announced_cell(action, outcome.history_messages)
        state.messages.extend(dict(message) for message in outcome.history_messages)
        state.turn += 1
        self.event_sink.emit(OutcomeProduced(outcome, turn))
        if self.cancellation.cancelled():
            return EngineStep(
                turn, prepared, reply, action, outcome, stop_reason="cancelled"
            )
        if outcome.stop_reason:
            return EngineStep(
                turn,
                prepared,
                reply,
                action,
                outcome,
                completion=outcome.completion,
                stop_reason=outcome.stop_reason,
            )
        completion = outcome.completion
        if completion is None:
            completion = self.completion.completion()
        if completion is not None:
            return EngineStep(
                turn,
                prepared,
                reply,
                action,
                outcome,
                completion=completion,
                stop_reason="submitted",
            )
        return EngineStep(turn, prepared, reply, action, outcome)

    def _state(
        self,
        value: RunState | Iterable[Mapping[str, Any]],
        max_turns: int | None,
    ) -> RunState:
        """把入参规整成 RunState：已是状态对象则沿用，否则按消息序列新建。"""
        if isinstance(value, RunState):
            state = value
            if max_turns is not None:
                state.max_turns = max_turns
        else:
            limit = self.max_turns if max_turns is None else max_turns
            state = RunState([dict(message) for message in value], limit)
        if state.max_turns < 0:
            raise ValueError("max_turns must be non-negative")
        return state

    def _record_interrupted(
        self, error: BaseException, turn: int, state: RunState
    ) -> None:
        """记录被打断的那批动作已经产生的结果，再让异常继续向上抛。

        批处理进行到一半时按下 Ctrl-C 仍然会终止本次运行；但先记录能让每个已声明
        的调用在对话记录和账本里都得到回答，于是下一个请求永远不会带上一个没有
        结果的调用。
        """
        outcome = interrupted_outcome(error)
        if outcome is None:
            return
        state.messages.extend(dict(message) for message in outcome.history_messages)
        try:
            self.event_sink.emit(OutcomeProduced(outcome, turn))
        except Exception:  # noqa: BLE001 - 要向上抛的是中断本身，不是这里
            pass

    @staticmethod
    def _note_unexecuted_cell(outcome: ExecutionOutcome, note: str) -> ExecutionOutcome:
        """把 ``note`` 附到模型即将读到的那条工具结果上。

        路由在这里才最终确定，所以这是"原生动作抢走了一个 cell"之后，所有
        executor 的结果都必须经过的唯一一处。提示附着在工具结果内部，是因为
        每种传输协议都会带上这段文本；而把独立消息插在工具批与它的结果之间，
        会被 Anthropic 直接拒绝。它和其他结果一样被记录，因此恢复出来的历史
        读到的字句与当时实时运行一致。
        """
        if not note:
            return outcome
        history = [dict(message) for message in outcome.history_messages]
        for message in reversed(history):
            content = message.get("content")
            if message.get("role") == "tool" and isinstance(content, str):
                message["content"] = content + note
                break
        else:
            return outcome
        observation = outcome.observation
        if isinstance(observation, str):
            observation += note
        return replace(
            outcome, history_messages=tuple(history), observation=observation
        )

    @staticmethod
    def _answer_run_cell(
        outcome: ExecutionOutcome, call: NativeToolCall
    ) -> ExecutionOutcome:
        """把 ``run_cell`` 那个 cell 的观测结果，回填成那次调用的工具结果。

        所有 executor 都用一条用户消息来回答 cell，这对围栏式 cell 是对的。
        但调用 ``run_cell`` 的那条回复带的是工具调用 id，而每种传输协议都要求
        下一个请求必须用工具结果回答那个 id，所以这里把观测结果搬过去。没有
        观测结果的情形（被取消或计划模式下的 cell）同样要闭合这次调用，并说明
        cell 并未运行。
        """
        history = [dict(message) for message in outcome.history_messages]
        texts = [
            str(message["content"])
            for message in history
            if message.get("role") == "user" and isinstance(message.get("content"), str)
        ]
        content = "\n\n".join(texts)
        if not content and isinstance(outcome.observation, str):
            content = outcome.observation
        result: dict[str, Any] = {
            "role": "tool",
            "tool_call_id": call.id,
            "wire_id": call.wire_id,
            "name": RUN_CELL_NAME,
            "content": content
            or (
                f"[Tool error] {RUN_CELL_NAME}: the cell did not run "
                f"({outcome.stop_reason or 'no observation was recorded'})"
            ),
            "is_error": not content,
        }
        # G-98：cell 看过的图片（只存引用，不存字节）随文本一起回答该调用；
        # 由各传输协议把它们放在结果旁边。
        images = [
            image
            for message in history
            if message.get("role") == "user" and isinstance(message.get("images"), list)
            for image in message["images"]
        ]
        if images:
            result["images"] = images
        rest = [message for message in history if message.get("role") != "user"]
        return replace(outcome, history_messages=(result, *rest))

    @staticmethod
    def _reply(value: ModelReply | Mapping[str, Any]) -> ModelReply:
        """把回复规整成 ModelReply 对象。"""
        return (
            value if isinstance(value, ModelReply) else ModelReply.from_mapping(value)
        )

    def _tools_withheld(self, state: RunState) -> bool:
        """下一次模型调用是否只提供 ``run_cell``、其余工具一概不给。

        当"已宣布 cell"的提示连续 ``ANNOUNCED_CELL_WITHHOLD_AFTER`` 条回复发出后
        为真（见 ``RUN_CELL_OFFERED_NOTE``）。对该次调用的回复会重置计数、或把
        计数推过阈值，于是其他工具在它之后的调用里回来；而 ``run_cell`` 会再次
        消失，除非它处于常驻提供状态（见 :meth:`_run_cell_sticky`）。
        """
        streak = self._circuit(state).announced_cell_streak
        return bool(streak == ANNOUNCED_CELL_WITHHOLD_AFTER)

    def _run_cell_sticky(self, state: RunState) -> bool:
        """下一次模型调用是否在工具之外**额外**提供 ``run_cell``。

        被扣留工具的那次调用仍然只提供 ``run_cell`` 本身。
        """
        if self._tools_withheld(state):
            return False
        return self._run_cell_standing(state)

    def _run_cell_standing(self, state: RunState) -> bool:
        """``run_cell`` 是否在本次会话的每次调用里都常驻提供。

        一旦本会话通过 ``run_cell`` 送过一个 cell 就为真：用过一次它的模型会
        学会"先发些填充工具，等被扣留工具的那次调用轮到自己"，所以干脆一直给它。
        熔断器的 ``run_cell_used`` 会从整条分支恢复，因此这一点能跨重启、续跑和
        上下文压缩存活。

        对于已知需要它的模型（``ProviderCapabilities.cell_tool``），从第一次调用
        起就为真。Step 5 Preview 从未挣得那次扣留调用：它在若干回复里宣布 cell，
        之间那些回复又发无文本的填充工具，为一个两行计算耗掉 32 个回合。
        """
        return (
            bool(self._circuit(state).run_cell_used)
            or getattr(self.model, "offers_run_cell", False) is True
        )

    def _circuit(self, state: RunState) -> ProgressCircuit:
        """取出（或新建并挂载）本次运行的无进展熔断器。"""
        existing = circuit_from_state(state)
        if existing is not None:
            return existing
        binder = getattr(self.executor, "bind_progress_circuit", None)
        if callable(binder):
            cast(Callable[[RunState], None], binder)(state)
            existing = circuit_from_state(state)
            if existing is not None:
                return existing
        circuit = ProgressCircuit()
        attach_progress_circuit(state, circuit)
        return circuit

    def _finish(
        self,
        state: RunState,
        completion: Any,
        stop_reason: str,
        *,
        progress_reason: str | None = None,
    ) -> EngineResult:
        """收尾：非"无进展"停止时保留完成记录，否则补一条恢复提示。"""
        if stop_reason != NO_PROGRESS_STOP_REASON:
            progress_reason = None
            completion_value = completion
        else:
            completion_value = None
            note = recovery_message(
                stop_reason,
                progress_reason=progress_reason,
                tool_names=(
                    (call.name for call in state.last_reply.tool_calls)
                    if state.last_reply is not None
                    else ()
                ),
            )
            if note is not None and (not state.messages or state.messages[-1] != note):
                state.messages.append(note)
        result = EngineResult(
            tuple(dict(message) for message in state.messages),
            completion_value,
            stop_reason,
            state.turn,
            state.last_reply,
            progress_reason=progress_reason,
        )
        self.event_sink.emit(RunFinished(result))
        return result
