"""Print the real tool calls and observations for each smolagents step."""

import argparse
import json
from datetime import date
from secrets import randbits

from smolagents import OpenAIModel, ToolCallingAgent
from smolagents.memory import ActionStep, FinalAnswerStep
from smolagents.monitoring import LogLevel
from smolagents.utils import AgentMaxStepsError

from campus_tools import build_tools
from daily_simulator import DailySeatSimulator, SIMULATION_DATE
from seat_request import SeatRequest
from campus_agent import CampusAgent, CampusModel

QUESTION = "帮我们安排两个连座，都要有电源，最好有一个靠窗。优先三楼，满座就选其他楼层里空位最多的那层。"
DEFAULT_MODEL = "qwen3.5:2b-q4_K_M"
INSTRUCTIONS = (
    "你是图书馆选座员。每轮选择一个工具，根据整句判断任务。"
    "与图书馆座位无关、无法识别需求或条件不支持时，直接用 final_answer 说明范围，禁止占座。"
    "用户直接说出想坐的位置、设施或偏好，就是要分座，人数默认1，不需要分配动词。"
    "这种情况调用 find_seat_options，preview_only=false，匹配后调用 assign_seats。"
    "如果用户只是问有没有、查看信息、要求推荐或明确不预订，preview_only=true，禁止分配。"
    "把不同说法翻译为座位属性。硬性条件必须同时满足，不得自行降级。"
    "楼层统计、指定座号详情和有备选楼层的任务先用 get_library_status。直接按条件找座用 find_seat_options。满座或无匹配时仅按用户授权换楼。选择具体座位时若先查状态，select_seat=true。用户要求分配时调用 assign_seats，option 填候选组序号。"
    "全部楼层或比较各层用 floor=0，带备选方案时只查首选楼层。"
    "只查询用户需要的楼层。条件查询先检查条件，收到结果再决定下一步。"
    "工具返回后使用已有结果。相同工具和参数不要再调用，超时也不要重试。"
    "数据够了、查不到或需要澄清，就立刻调用 final_answer，answer 填简短说明。"
)


def create_model(model_id: str = DEFAULT_MODEL) -> OpenAIModel:
    return CampusModel(
        model_id=model_id,
        api_base="http://127.0.0.1:11434/v1",
        api_key="ollama",
        client_kwargs={"timeout": 60.0, "max_retries": 0},
        temperature=0,
        reasoning_effort="none",
    )


def create_agent(model: OpenAIModel, seed: int, today: date, scenario: str, world=None, student=None, token=None) -> ToolCallingAgent:
    world = world or DailySeatSimulator(seed, scenario)
    request = SeatRequest("", student, token)
    return CampusAgent(
        today=today,
        world=world, request=request,
        tools=build_tools(seed, today, scenario, world=world, request=request),
        model=model,
        instructions=INSTRUCTIONS,
        max_steps=7 if hasattr(world, "commit_students") else 5,
        verbosity_level=LogLevel.OFF,
    )


def run_agent(model: OpenAIModel, question: str, seed: int, today: date, scenario: str) -> bool:
    agent = create_agent(model, seed, today, scenario)
    print(f"\n模拟场景 {scenario} | 种子 {seed} | 日期 {today} | 模型 {model.model_id}", flush=True)
    print(f"用户：{question}", flush=True)
    last_step = 0

    for event in agent.run(question, stream=True):
        if isinstance(event, ActionStep) and event.step_number > last_step:
            last_step = event.step_number
            for call in event.tool_calls or []:
                arguments = json.dumps(call.arguments, ensure_ascii=False)
                print(f"第 {event.step_number} 轮 · 调用 {call.name}({arguments})", flush=True)
            if event.observations and not event.is_final_answer:
                print(f"  工具结果 → 回传模型：{event.observations}", flush=True)
            if event.is_final_answer and not event.tool_calls:
                print(f"第 {event.step_number} 轮 · " + ("模型文本回答" if event.model_output else "范围检查"))
            if event.error:
                print(f"第 {event.step_number} 轮 · {type(event.error).__name__}：{event.error}", flush=True)
        elif isinstance(event, FinalAnswerStep):
            reached_limit = isinstance(agent.memory.steps[-1].error, AgentMaxStepsError)
            label = "达到步数上限，框架回退回答" if reached_limit else "最终回答"
            print(f"{label}（模拟数据）：{event.output}", flush=True)
            return not reached_limit

    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=["random", "available", "full", "both"], default="random")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--date", type=date.fromisoformat)
    parser.add_argument("--question", default=QUESTION)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()

    seed = args.seed if args.seed is not None else randbits(32)
    today = args.date or SIMULATION_DATE
    model = create_model(args.model)
    scenarios = ("available", "full") if args.scenario == "both" else (args.scenario,)
    results = [run_agent(model, args.question, seed, today, scenario) for scenario in scenarios]
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
