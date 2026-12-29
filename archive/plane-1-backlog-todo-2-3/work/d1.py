from pathlib import Path
import json,re
out=Path('outputs/D1-范围与契约');out.mkdir(exist_ok=True)
schema={"type":"object","required":["event_id","revision","request_id","attempt_id","tenant_id","account_id","key_id","route_id","model_alias","upstream_model","config_revision","price_version","occurred_at","attempt_status","usage_status","usage","currency","provider_cost","billable_amount"],"additionalProperties":False,"properties":{}}
for key in schema["required"]:
 schema["properties"][key]={"type":"string","minLength":1}
schema["properties"].update({
"revision":{"type":"integer","minimum":1},
"occurred_at":{"type":"string","format":"date-time"},
"attempt_status":{"enum":["completed","failed","cancelled","incomplete"]},
"usage_status":{"enum":["confirmed","pending"]},
"usage":{"type":"object","required":["input_uncached","input_cache_read","input_cache_write","output"],"additionalProperties":False,"properties":{k:{"type":["integer","null"],"minimum":0} for k in ["input_uncached","input_cache_read","input_cache_write","output"]}},
"provider_cost":{"type":["string","null"],"pattern":r"^[0-9]+\.[0-9]{12}$"},
"billable_amount":{"type":["string","null"],"pattern":r"^[0-9]+\.[0-9]{12}$"},
"currency":{"type":"string","pattern":"^[A-Z]{3}$"}
})
schema["allOf"]=[{"if":{"properties":{"usage_status":{"const":"confirmed"}}},"then":{"properties":{"usage":{"properties":{k:{"type":"integer","minimum":0} for k in ["input_uncached","input_cache_read","input_cache_write","output"]}},"provider_cost":{"type":"string"},"billable_amount":{"type":"string"}}}}]
tool={"name":"read_fixture","description":"Read the allowed local fixture file.","parameters":{"type":"object","properties":{"path":{"type":"string","enum":["fixture.txt"]}},"required":["path"],"additionalProperties":False}}
u={"role":"user","content":"Read fixture.txt with read_fixture and report its value."}
args=json.dumps({"path":"fixture.txt"})
chatreq={"model":"coding-chat","messages":[u],"tools":[{"type":"function","function":tool}],"stream":False,"max_completion_tokens":512}
chatcall={"role":"assistant","content":None,"tool_calls":[{"id":"call_demo","type":"function","function":{"name":tool["name"],"arguments":args}}]}
chatresp={"id":"chatcmpl_demo","object":"chat.completion","created":1798502400,"model":"coding-chat","choices":[{"index":0,"message":chatcall,"finish_reason":"tool_calls"}],"usage":{"prompt_tokens":1000,"completion_tokens":100,"total_tokens":1100}}
chatnext={**chatreq,"messages":[u,chatcall,{"role":"tool","tool_call_id":"call_demo","content":"nonce-D2-example"}]}
respreq={"model":"coding-responses","input":[u],"tools":[{"type":"function",**tool,"strict":True}],"stream":False,"store":False,"max_output_tokens":512}
responsecall={"id":"fc_demo","type":"function_call","call_id":"call_demo","name":tool["name"],"arguments":args,"status":"completed"}
respresp={"id":"resp_demo","object":"response","created_at":1798502400,"status":"completed","model":"coding-responses","output":[responsecall],"usage":{"input_tokens":1000,"output_tokens":100,"total_tokens":1100}}
respnext={**respreq,"input":[u,responsecall,{"type":"function_call_output","call_id":"call_demo","output":"nonce-D2-example"}]}
msgreq={"model":"coding-messages","max_tokens":512,"messages":[u],"tools":[{"name":tool["name"],"description":tool["description"],"input_schema":tool["parameters"]}],"stream":False}
msgcall={"type":"tool_use","id":"toolu_demo","name":tool["name"],"input":{"path":"fixture.txt"}}
msgresp={"id":"msg_demo","type":"message","role":"assistant","model":"coding-messages","content":[msgcall],"stop_reason":"tool_use","stop_sequence":None,"usage":{"input_tokens":1000,"output_tokens":100}}
msgnext={**msgreq,"messages":[u,{"role":"assistant","content":[msgcall]},{"role":"user","content":[{"type":"tool_result","tool_use_id":"toolu_demo","content":"nonce-D2-example"}]}]}
events=[]
for idx,(key,inp,op,cost) in enumerate([('key_dev',1000,100,'0.002800000000'),('key_dev',1500,200,'0.004600000000'),('key_ci',500,100,'0.001800000000')],1):
 events.append({"event_id":f"evt_{idx}","revision":1,"request_id":f"req_{idx}","attempt_id":f"att_{idx}_1","tenant_id":"tenant_demo","account_id":"account_demo","key_id":key,"route_id":"route_demo","model_alias":"coding-chat","upstream_model":"FIXTURE_MODEL","config_revision":"cfg_demo","price_version":"cny_demo_v1","occurred_at":"2026-12-29T12:00:00+08:00","attempt_status":"completed","usage_status":"confirmed","usage":{"input_uncached":inp,"input_cache_read":0,"input_cache_write":0,"output":op},"currency":"CNY","provider_cost":cost,"billable_amount":cost})
pending={**events[0],"event_id":"evt_4","request_id":"req_4","attempt_id":"att_4_1","attempt_status":"incomplete","usage_status":"pending","usage":{k:None for k in events[0]["usage"]},"provider_cost":None,"billable_amount":None}
data={"contract_version":"d1-0.1-review","status":"draft_pending_external_configuration","examples_are_synthetic":True,
"protocol_fixtures":{"chat":{"request":chatreq,"tool_response":chatresp,"next_request":chatnext},"responses":{"request":respreq,"tool_response":respresp,"next_request":respnext},"messages":{"request":msgreq,"tool_response":msgresp,"next_request":msgnext}},
"usage_event_schema":schema,"usage_events":events+[pending],
"expected_billing":{"currency":"CNY","key_dev":"0.007400000000","key_ci":"0.001800000000","account_total_confirmed":"0.009200000000","pending_attempt_count":1},
"example_prices":{"id":"cny_demo_v1","currency":"CNY","per_million":{"input_uncached":"2.000000000000","output":"8.000000000000"}}}
(out/'契约样本.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
