<p align="center"><img src="static/images/fanfan-mascot-yellow.png" width="112" alt="Mili, the Fanfan Zhijiao mascot"></p>
<h1 align="center">Fanfan Zhijiao · 饭饭之交</h1>
<p align="center"><a href="README.md">简体中文</a> · <strong>English</strong></p>
<p align="center">Decide what to cook after work with the ingredients you already have.</p>

<p align="center"><a href="#a-dinner-card-in-practice">See a dinner card</a> · <a href="#run-locally">Run from source</a> · <a href="#first-time-setup">Set up your account and model</a></p>

On your way home, tell Mili how many people are eating, what's in the fridge, and how much time you want to spend cooking. Mili suggests one home-style dish at a time. Each card brings together ingredient quantities, a shopping list, and a time estimate when available, so you can decide whether to stop at the shop.

> **Try it yourself.** Host the app and open it in a desktop or mobile browser. Chat uses your own model API key. Recipe illustrations are optional and configured separately.

## From choosing a dish to cooking it

- **Pick dinner.** Start with “今天吃啥” (What should I eat today?), ask for something quick, or name a dish. Set the number of servings and any ingredients you avoid. You can update these in your food preferences later.
- **Cook from the card.** Check the ingredients, shopping list, and steps. Ask for another dish or save a favorite for next time.
- **Generate an illustration.** To see what the finished dish might look like, configure an Alibaba Cloud Model Studio image API key and Beijing workspace ID. Image usage is billed to that service account.
- **Switch devices.** Sign in to the same deployment on your phone or computer to access your chats, preferences, and recommendations. Tap Mili to interact on the web. The repository also includes source code and a launcher for the macOS desktop pet.

## A dinner card in practice

> “I'm cooking for one. I have two eggs and feel like making tomato and egg stir-fry. I can stop at the shop on the way home. Can I make it in about twenty minutes?”

For this dish, the ingredient list includes both eggs and tomatoes. Since you already have the eggs, the shopping list only needs tomatoes. The estimated time includes washing, chopping, and cooking, so you can decide whether to make it tonight or tap “换一道” (Try another dish).

| Question | What the card gives you |
| --- | --- |
| Do I have enough time? | An estimate for prep and cooking when the recipe gives enough information. |
| How much should I prepare? | Quantities scaled to the number of diners, using measures like half a bowl or a small handful. |
| What should I pick up? | Missing ingredients and approximate quantities, taking into account what you said you have. |
| What do I do first? | Three to five steps you can follow at the stove. |

## Where recipes come from

The default setup searches a public collection of home-style recipes. Your chosen model receives the reference instructions along with your serving count, dietary preferences, time limit, and available ingredients. The app checks the dish name, ingredients, steps, and shopping list before saving the recommendation. When you ask for another dish, it considers suggestions already shown in the current round to reduce repetition.

## Run locally

Use Python 3.12. In a macOS or Linux terminal, run:

```bash
git clone https://github.com/ma1282097762-yy/fanfan-zhijiao.git
cd fanfan-zhijiao
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -c requirements.lock
cp .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
```

On first setup, set `AUTH_SECRET` in your local `.env` to the random value printed by the last command. Keep it for future restarts. To start the service, run:

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 18788
```

Open [Fanfan Zhijiao on this computer](http://127.0.0.1:18788/). For access from a phone or another computer, deploy the service at an address reachable from that device. Configure HTTPS before entering passwords or API keys on a public deployment.

## First-time setup

Open “账号” (Account) and register with an email address and a password of at least 10 characters. Save the backup recovery code so you can reset your password later. Registration does not require email verification.

After signing in, open Account again. Choose DeepSeek, Qwen (Beijing), Kimi, OpenAI, SiliconFlow, or OpenRouter. Check the model ID, enter an API key issued by that provider, and save. You can then return to chat. Model access and quotas depend on your provider account.

## Accounts, costs, and data

Each deployment starts with its own database. Users register on that deployment and pay for model usage through their own provider accounts. Using the same email on two independent deployments creates separate accounts and records.

The server stores accounts and meal records in `DATA_DIR` (default `./data`). API keys are encrypted per account. When migrating or redeploying, back up the data directory and `AUTH_SECRET`. Use a persistent volume for container deployments. Your model provider receives the inputs needed to generate a reply. You can delete your model configuration in Account and clear your meal and chat records in food preferences.

## Project layout

| Directory | Contents |
| --- | --- |
| `app/meal/` | Meal conversations, recipe recommendations, history, favorites, and illustrations |
| `app/data_access/` | Accounts, sessions, and access to personal data |
| `app/gateway/` | Model requests and provider adapters |
| `static/` | Desktop and mobile web interface, mascot assets, and interactions |
| `desktop/macos/` | Source code, asset notes, and launcher for the desktop pet |
| `tests/` | Automated tests for account isolation, recipe flows, chat history, and more |

## License

Fanfan Zhijiao uses the [MIT License](LICENSE). Bundled third-party components retain their respective licenses.
