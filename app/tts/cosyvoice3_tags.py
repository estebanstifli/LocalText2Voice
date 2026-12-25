"""Natural-language emotion presets for CosyVoice3 instruction mode."""

EMOTION_INSTRUCTIONS = {
    "happy": "Speak with a happy and cheerful tone.",
    "sad": "Speak with a sad and subdued tone.",
    "angry": "Speak with an angry and forceful tone.",
    "fear": "Speak with a fearful and tense tone.",
    "surprise": "Speak with a surprised tone.",
    "calm": "Speak calmly and gently.",
    "melancholic": "Speak with a melancholic and reflective tone.",
    "disgust": "Speak with a disgusted tone.",
}

STYLE_INSTRUCTIONS = {
    "Whispering": "Speak in a soft whisper.",
    "Narration": "Speak as a clear, natural audiobook narrator.",
    "Energetic": "Speak energetically and enthusiastically.",
}


def emotion_instruction(name, value):
    if name == "off" or not value.get("emo_alpha", 1):
        return ""
    if value.get("emotion_source") == "custom":
        return str(value["emo_text"]).strip()
    return EMOTION_INSTRUCTIONS.get(name, f"Speak with a {name.replace('_', ' ')} tone.")
