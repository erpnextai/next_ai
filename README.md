# NextAI - Frappe Custom App

## Summary
**NextAI** is a custom Frappe app that brings LLMs (**Gemini, OpenAI, Claude, Groq, Ollama** and any **OpenAI-compatible** service) into the **ERPNext ecosystem**. It is designed to improve content creation, automate routine tasks, and enhance overall business communication.

#### With **NextAI**, users can:
- ✨ **Generate ready-to-use content** such as Terms & Conditions, policies, and other formal documents directly within text editor fields.
- 📝 **Correct grammar and improve clarity** in real-time, ensuring professional communication across the ERP.
- 🚀 **Enhance existing content intelligently** by applying contextual improvements based on user prompts.
- 🤝 **Streamline collaboration** by embedding AI capabilities directly inside ERPNext workflows, making them faster, smarter, and more efficient.

## 💡 Why NextAI?  

By embedding AI directly into **ERPNext & Frappe**, NextAI eliminates the need to switch between external tools for content generation or editing.  

✅ Increased **productivity**  
✅ Consistent, **high-quality content**  
✅ Reduced manual effort in drafting & reviewing  
✅ A **smarter ERP system** that grows with your business  

## Version Support
NextAI supports the following Frappe versions:
- **Version 14**
- **Version 15**

## How To Use?
1. Navigate to any text editor field where AI content is needed.
2. You will see a button labeled **"NextAI"**.
3. Enter your **prompt** in the field (e.g., "Generate privacy policy").
4. Click the **NextAI** button.
5. The AI-generated content will be inserted into the field based on your prompt.

![WhatsApp Image 2025-06-24 at 9 19 28 PM](https://github.com/user-attachments/assets/6ea75a79-5ca2-4650-bed7-2d1ed151e04e)


## How to Set Up:

* [How to configure the app? - Video](https://www.erpnextai.in/video)
* [How to setup?](next_ai/docs/how-to-setup.md)

1. **`NextAI Provider`**: create one record per AI service you want to use and enter its API key (and Base URL where needed). Use **Test Connection** to verify it and **Sync Models** to pull the provider's current model list.
2. **`NextAI Settings`**: pick the **Default Provider** and **Model**. Optionally add **Fallback Models** (from any provider) that are tried automatically when the default model is rate-limited or unavailable.
3. **`NextAI Model Info`**: the list of models (Gemini, Claude and Groq defaults come from fixtures; others are added by **Sync Models**). Optionally enter per-token pricing to see estimated cost in the Usage Log.
4. Make sure the user has the **`NextAI User`** or **`System Manager`** role. Only these users can use NextAI; this is enforced on the server as well.

### Supported Providers

| Platform | What you need |
|---|---|
| Gemini | API key from [Google AI Studio](https://aistudio.google.com/apikey) (free tier available) |
| OpenAI | API key from [platform.openai.com](https://platform.openai.com/api-keys) |
| Anthropic (Claude) | API key from the [Claude Console](https://console.anthropic.com/) |
| Groq | API key from [console.groq.com](https://console.groq.com/keys) |
| Ollama | A running Ollama server (self-hosted; data stays on your infrastructure). Base URL defaults to `http://localhost:11434` |
| OpenAI Compatible | Base URL (+ key) of any OpenAI-compatible API: OpenRouter, DeepSeek, Together, LM Studio, vLLM, LiteLLM, ... |

> **Upgrading from an older version:** `bench migrate` automatically moves your existing Gemini API key from NextAI Settings into a new `NextAI Provider` named *Gemini*.

### Supported Field Types

NextAI currently supports the following field types:

* **Markdown Editor**
* **Small Text**
* **Long Text**
* **HTML Editor**
* **Text Editor**
* **Code**

---

### Need Assistance?

If you have any questions or require support, please feel free to raise a ticket using the link below. Our team will be happy to assist you.

👉 [NextAI Support Ticket](https://www.erpnextai.in/support)


## Future Updates

- Preview / accept / regenerate dialog and quick actions (fix grammar, shorten, change tone, translate).
- Document-aware generation (use the current document's data in prompts).
- We are also planning to introduce **AI-enhanced personal chat** within the system.

## 🌍 Join Our Community  

We’re building an active community around NextAI where you can:  

- Stay updated with the latest features and improvements  
- Share ideas, feedback, and real-world use cases  
- Connect with other ERPNext + AI enthusiasts  

👉 **Get Assured up to 1500 Free AI Hits per day** with NextAI.  
We’re working to scale this to **10,000 Free Hits** so you can explore more without limits.  

### 📲 Join Us Today  

- [💬 WhatsApp Community](https://chat.whatsapp.com/IfQw1uyyZZw8jYt9DAKEPT)  
- [📢 Telegram Channel](https://t.me/+W1AaBVyz2sRmZWVl)  