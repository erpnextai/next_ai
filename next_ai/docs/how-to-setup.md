# **NextAI Setup Guide**

---

## [**How to Get the Gemini API Key**](https://www.erpnextai.in/video)

### **Step 1**
Go to [Google AI Studio (Gemini)](https://aistudio.google.com/) and click **Get API Key**.

![Step 1](image.png)

### **Step 2**
After clicking **Get API Key**, you'll see the **Create API Key** option.  
Click it, and a prompt will appear with your API Key. **Copy this key**.

![Step 2](image-1.png)

---

## **Integrating Gemini with NextAI**

Once you have the API Key:

1. Open **NextAI Provider** → **New**, enter a name (e.g. *Gemini*), choose the **Platform**, paste the **API Key** and save.
2. Click **Test Connection** to verify the key, and **Sync Models** to add the models your key can use.
3. Open **NextAI Settings**, choose the provider as **Default Provider** and pick a **Model**.
4. (Optional) For Gemini, check **Is Subscription** if you have a paid plan.
5. (Optional) Add **Fallback Models**, for example a Claude or local Ollama model to use when Gemini's free-tier limit is reached.

The same steps work for OpenAI, Anthropic (Claude), Groq, Ollama and OpenAI-compatible services.

![NextAI Setting](image-2.png)

--

## Using NextAI
Once you have completed the previous setup steps, follow these instructions to finish the integration and assign roles.

###### Assigning the NextAI User Role
- Go to the User doctype.
- Select the NextAI User role for the users who should have access to NextAI features.

![Assigning User Role](image-4.png)

###### Viewing the NextAI Icon
After assigning roles, you will notice a new icon in relevant fields, indicating that NextAI features are enabled.

![NextAI](image-5.png)

This completes the process of enabling and configuring NextAI for your users. You are now ready to leverage NextAI's capabilities in your workflow.

