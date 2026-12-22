"""Paired, read-only second-step probes. Vary only the tool's observation within each pair."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_agent import create_agent, create_model, DEFAULT_MODEL, SIMULATION_DATE
from student_library import StudentLibrary
from library_info import lookup

def scenarios(agent):
    q = "三楼有空位就帮我找一个三楼座位，否则帮我找二楼座位。"
    for count in (12,0):
        obs = {"floors":[dict(floor=3,available=count,capacity=661)]}
        yield ("floor", q, "get_library_status", {"floor":3}, obs,
               "find_seat_options", {"floor":3 if count else 2})
    q = "帮我在三楼分一个靠窗的座位，没有合适的就告诉我。"
    agent.request.parse(q)
    args = dict(floor=3,required="window")
    result = json.loads(agent.tools["find_seat_options"](**args))
    assert result["options"]
    for options in (result["options"][:1],[]):
        yield ("seat", q, "find_seat_options", args, dict(result,options=options),
               "assign_seats" if options else "final_answer", {"option":1} if options else {})
    q = "《数据结构》在哪？如果有不同版本就先问我。"
    data = lookup("数据结构","")
    assert data["status"]=="choose"
    for records in (data["records"][:1],data["records"]):
        single = len(records)==1
        yield ("book", q, "search_catalog", {"title":"数据结构"},
               dict(data,records=records,status="exact" if single else "choose"),
               "locate_book" if single else "final_answer", {"record_id":records[0]["id"]} if single else {})

def main(path):
    model = create_model(DEFAULT_MODEL)
    world = StudentLibrary()
    world.seek(600)
    before = world.snapshot()
    agent = create_agent(model,20261101,SIMULATION_DATE,"random",world)
    with model.client, path.open("x") as out:
        for pair, question, name, arguments, obs, expected, required in scenarios(agent):
            prompt = "你是图书馆助手。只根据已返回的工具结果和读者要求决定下一步。每轮只调用一个工具，需要澄清或结束用 final_answer。"
            messages = [
                dict(role="system",content=prompt), dict(role="user",content=question),
                dict(role="assistant",tool_calls=[dict(id="test1",type="function",
                     function=dict(name=name,arguments=json.dumps(arguments,ensure_ascii=False)))]),
                dict(role="tool",tool_call_id="test1",content=json.dumps(obs,ensure_ascii=False))]
            tools=list(agent.tools.values())
            chat=model.generate(messages,stop_sequences=["Observation:","Calling tools:"],tools_to_call_from=tools)
            calls=[]
            for c in chat.tool_calls or []:
                args=c.function.arguments
                if isinstance(args,str):
                    try: args=json.loads(args)
                    except ValueError: pass
                calls.append(dict(name=c.function.name,args=args))
            passed=(len(calls)==1 and calls[0]["name"]==expected and isinstance(calls[0]["args"],dict)
                    and all(calls[0]["args"].get(k)==v for k,v in required.items()))
            row=dict(pair=pair,model=model.model_id,messages=messages,tools=[t.name for t in tools],
                     expected=expected,required=required,proposals=calls,passed=passed,
                     direct_answer=chat.content if not calls else None)
            print(json.dumps(row,ensure_ascii=False),file=out,flush=True)
            print(pair,expected,required,calls,passed,flush=True)
    assert world.snapshot()==before

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("path",type=Path)
    main(parser.parse_args().path)
