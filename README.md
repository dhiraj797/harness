# 🧪 Harness Playground

A small web app that shows **harness engineering** in action: the code *around* an
AI model that turns it into a useful agent.

Give the agent a task like *"What is 15% of the total revenue in sales.csv?"* and watch
every step: the model asks for a tool, the harness checks and runs it, sends the result
back, and repeats until there's an answer.

![screenshot](docs/screenshot.png)

**⚖️ Compare mode** (the default) runs the same question twice, side by side:
*AI alone* (no tools, no rules, so the answer is marked **unverified**) vs *AI + harness*
(checks your data, follows rules, keeps an audit trail). It's the quickest way to
show non-technical people why the harness matters.

Below the comparison, the **audit trail** lists every step the harness took. Each step
has a plain-English note and, beside it, **the real Python code that ran** for that step.
The snippets are read from the source files at runtime (`harness/code_view.py`), and a
test fails if they ever stop matching the code.

![compare mode](docs/compare.png)

## What it demonstrates

| Harness feature | Where it is in the code | Try this |
|---|---|---|
| **Agent loop** | `harness/agent.py` → `run_agent()` | Any task; watch the trace |
| **Tools** | `harness/tools.py` | Turn **Tools** off: the model can only guess |
| **System prompt** | `SYSTEM_PROMPT` in `harness/agent.py` | Turn it off and compare the answers |
| **Safety checks** | `DANGEROUS_TOOLS` + the check in `run_agent()` | Ask it to *"Delete employees.csv"* with safety on, then off |
| **Step limit** | `max_steps` in `HarnessConfig` | Set the limit to 1 on a multi-step task |
| **Effort** | `output_config.effort` | Compare speed and token counts |
| **Error recovery** | tool errors go back to the model as `is_error` | Ask about a file that doesn't exist |

Uploaded files (.csv, .txt, .md, max 5 MB) live only in the visitor's browser session.
Nothing is saved on the server, and "delete" only removes the session copy.

## Project layout

```
app.py                  Streamlit web page (UI only)
harness/agent.py        the agent loop + harness switches
harness/tools.py        tool definitions and their Python code
harness/workspace.py    sample + uploaded files (in memory)
harness/llm.py          connects to Claude on Microsoft Foundry
samples/                built-in demo files
tests/                  tests that use a fake model (free, no key needed)
startup.sh              how Azure starts the app
.github/workflows/      GitHub Actions: test, then deploy to Azure
```

## Run it on your computer

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pytest                           # runs the tests with a fake model
```

Then set your Foundry details (see step 1 below) and start the app:

```bash
export ANTHROPIC_FOUNDRY_API_KEY="your-key"        # Windows PowerShell: $env:ANTHROPIC_FOUNDRY_API_KEY="your-key"
export ANTHROPIC_FOUNDRY_RESOURCE="your-resource-name"
streamlit run app.py
```

It opens at http://localhost:8501.

## Deploy to Azure

You do steps 1–3 once. After that, every push to `main` tests and deploys automatically.

### 1. Deploy Claude in Microsoft Foundry

1. Go to the [Microsoft Foundry portal](https://ai.azure.com) and create (or open) a Foundry resource.
2. In the model catalog, find **Claude Opus 5.5** and deploy it. Note the **deployment name**
   (for example `claude-opus-5-5`).
3. From the resource's **Keys and Endpoint** page, copy:
   - the **key** → this is `ANTHROPIC_FOUNDRY_API_KEY`
   - the **resource name** (the part before `.services.ai.azure.com`) → `ANTHROPIC_FOUNDRY_RESOURCE`

### 2. Create the App Service

The easiest place to run these commands is **Azure Cloud Shell** (the `>_` icon at the top of
the [Azure portal](https://portal.azure.com)), so you don't need to install anything.
Pick your own app name in place of `harness-playground-YOURNAME`; it must be unique across Azure.

```bash
RG=harness-demo-rg
APP=harness-playground-YOURNAME
```

```bash
az group create --name $RG --location eastus
```

```bash
az appservice plan create --resource-group $RG --name harness-plan --is-linux --sku B1
```

```bash
az webapp create --resource-group $RG --plan harness-plan --name $APP --runtime "PYTHON:3.12"
```

Tell Azure how to start the app, and turn on WebSockets (Streamlit needs them):

```bash
az webapp config set --resource-group $RG --name $APP --startup-file "bash startup.sh" --web-sockets-enabled true
```

Add your settings. Azure stores these securely and gives them to the app as environment variables:

```bash
az webapp config appsettings set --resource-group $RG --name $APP --settings \
  ANTHROPIC_FOUNDRY_API_KEY="your-key" \
  ANTHROPIC_FOUNDRY_RESOURCE="your-resource-name" \
  CLAUDE_MODEL="claude-opus-5-5" \
  SCM_DO_BUILD_DURING_DEPLOYMENT=true
```

### 3. Connect GitHub to Azure

Allow deployments with a publish profile:

```bash
az resource update --resource-group $RG --name scm --namespace Microsoft.Web \
  --resource-type basicPublishingCredentialsPolicies --parent sites/$APP --set properties.allow=true
```

Print the publish profile (a block of XML) and copy all of it:

```bash
az webapp deployment list-publishing-profiles --resource-group $RG --name $APP --xml
```

Then in your GitHub repository go to **Settings → Secrets and variables → Actions**:

- **Secrets** tab → *New repository secret*: name `AZURE_WEBAPP_PUBLISH_PROFILE`, value = the XML.
- **Variables** tab → *New repository variable*: name `AZURE_WEBAPP_NAME`, value = your app name.

### 4. Deploy

Merge your work into `main` (or open the **Actions** tab, pick *Test and deploy to Azure*,
and click **Run workflow**). When it finishes, open `https://<your-app-name>.azurewebsites.net`.
The first start takes a minute or two while Azure installs the packages.

**If something goes wrong**, view the live logs:

```bash
az webapp log tail --resource-group $RG --name $APP
```

## Costs and safety

- The **B1** App Service plan costs a small fixed monthly amount. Delete everything when you're
  done with `az group delete --name harness-demo-rg`.
- Every agent run calls Claude and costs tokens. The page shows the token count for each run.
  The step limit and the 5 MB upload cap keep any single run small. For a demo with a public link,
  consider adding a spending alert in Azure Cost Management.
- Never commit API keys. They belong in App Service settings (or a local environment variable).
