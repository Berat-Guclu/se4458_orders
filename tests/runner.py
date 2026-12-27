"""Local interpreter limited to the ASL features used in this project."""
import copy
import json
from types import SimpleNamespace
from build import resources

def get(data, path, attempt=0):
    if path == '$$.State.RetryCount':
        return attempt
    for key in path.split('.')[1:]:
        data = data[key]
    return data


class Runner:
    def __init__(self):
        self.fns = {}
        self.trace = []
        for name, resource in resources.items():
            if resource['Type'] == 'AWS::Lambda::Function':
                code = resource['Properties']['Code']['ZipFile']
                mod = {}
                exec(compile(code, name+'.py', 'exec'),mod)
                self.fns[name] = SimpleNamespace(**mod)

    def run(self, workflow, data):
        spec = resources[workflow+'Flow']['Properties']
        return self.execute(json.loads(spec['DefinitionString']), data)

    def execute(self, flow, data):
        name = flow['StartAt']
        for step in range(50):
            state = flow['States'][name]
            t = state['Type']
            if t == 'Succeed':
                return data
            if t == 'Fail':
                if state['Error'] == 'OrderRejected':
                    assert get(data,state['CausePath'])
                    return data
                raise RuntimeError(data)
            if t == 'Choice':
                name = state['Default']
                for cond in state['Choices']:
                    try:
                        value = get(data,cond['Variable'])
                    except KeyError:
                        continue
                    if cond.get('IsPresent') or value == cond['StringEquals']:
                        name = cond['Next']
                        break
                continue
            attempt = 0
            while True:
                self.trace.append(name)
                try:
                    if t == 'Task':
                        fn = state['Resource'][2:-4]
                        payload = copy.deepcopy(data)
                        if 'Parameters' in state:
                            payload = {k[:-2] if k.endswith('.$') else k:
                                       get(payload,v,attempt) if k.endswith('.$') else v
                                       for k,v in state['Parameters'].items()}
                        out = self.fns[fn].handler(payload,None)
                    elif t == 'Map':
                        out = [self.execute(state['ItemProcessor'],i) for i in get(data,state['ItemsPath'])]
                    elif t == 'Parallel':
                        out = [self.execute(branch,copy.deepcopy(data)) for branch in state['Branches']]
                    elif t == 'Pass':
                        out = state['Result']
                    else:
                        raise ValueError(t)
                    json.dumps(out,allow_nan=False)
                    break
                except Exception as exc:
                    err = type(exc).__name__
                    rule = next((r for r in state.get('Retry',[]) if
                                 {err,'States.TaskFailed'}.intersection(r['ErrorEquals'])),None)
                    if rule and attempt < rule['MaxAttempts']:
                        attempt += 1
                        continue
                    catch = next((c for c in state.get('Catch',[]) if
                                  {err,'States.ALL'}.intersection(c['ErrorEquals'])),None)
                    if not catch:
                        raise
                    out = {'Error':err,'Cause':str(exc)}
                    state = catch
                    break
            if 'ResultPath' in state:
                data[state['ResultPath'][2:]] = out
            else:
                data = out
            if state.get('End'):
                return data
            name = state['Next']
        raise RuntimeError('Exceeded test runner step limit')
