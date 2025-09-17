from datetime import datetime

class Thread:
    def __init__(self, thread_id, topic, initial_message, assigned_agent, llm_instance):
        self.thread_id = thread_id
        self.topic = topic
        self.messages = [initial_message]
        self.summaries = []  # List of short text summaries or insights
        self.open_issues = []  # List of outstanding questions/tasks in this thread
        self.assigned_agent = assigned_agent
        self.status = "open"
        self.created_at = datetime.now()
        self.last_activity = datetime.now()
        self.llm_instance = llm_instance  # Must be provided if dynamic extraction is desired
        print(f"New Thread [{self.thread_id}]: {self.topic}")

    def add_message(self, speaker, message, timestamp):
        self.messages.append((speaker, message, timestamp))
        self.last_activity = timestamp

        # Automatically update open issues after each message, if LLM is set
        if self.llm_instance:
            self.update_open_issues_llm()

    def add_summary(self, summary_text):
        if summary_text and summary_text.strip():
            self.summaries.append(summary_text)

    def update_open_issues_llm(self):
        """
        Uses LLM to extract current open issues/questions/tasks from the thread context.
        Updates self.open_issues automatically.
        """
        thread_str = "\n".join([f"{speaker}: {msg}" for speaker, msg, _ in self.messages])
        prompt = (
            "You are an expert assistant reviewing the following conversation thread "
            "among multiple agents and a client. Carefully read the messages and extract all unresolved requests, "
            "questions, health concerns for which a plan is required, or tasks that still need attention (open issues).\n\n"
            f"CONVERSATION:\n{thread_str}\n\n"
            "Respond ONLY with a JSON array of strings. The JSON must be syntactically valid. "
            "Do NOT add any text before or after the JSON array. Make sure you separate your list items with commas."
            "For example: ['task1', 'task2', 'task3']"
        )
        try:
            llm_resp = self.llm_instance.generate(prompt)
            # print("LLM response for thread analysis:", repr(llm_resp))
            open_issues = []
            import json
            open_issues = json.loads(llm_resp)
            # Only update if valid, remove duplicates and blank issues
            self.open_issues = list({issue.strip() for issue in open_issues if issue and issue.strip()})
        except Exception as e:
            print(f"Could not update open issues via LLM: {e}")

    def close(self):
        self.status = "closed"
        print(f"Thread [{self.thread_id}] closed: {self.topic}")

    def get_thread_context_str(self, max_summary=3, max_messages=5, current_time=None):
        recent_messages = self.messages[-max_messages:] if self.messages else []
        summary_text = "\n".join(self.summaries[-max_summary:]) if self.summaries else "No summary yet."
        message_str = "\n".join([
            f"[{ts.strftime('%m/%d/%y, %I:%M %p')}] {speaker}: {msg}"
            for speaker, msg, ts in recent_messages
        ])
        open_issues_str = "\n".join([f"- {issue}" for issue in self.open_issues]) if self.open_issues else "No open issues."
        time_context = ""
        if current_time:
            time_context = f"CURRENT DATE/TIME: {current_time.strftime('%A, %B %d, %Y at %I:%M %p')}\n"
            time_context += "BUSINESS HOURS: 9:00 AM - 6:00 PM (Monday-Friday)\n"
        context = (
            f"Thread ID: {self.thread_id}\n"
            f"Topic: {self.topic}\n"
            f"Status: {self.status}\n\n"
            f"{time_context}\n"
            f"Summary (last {max_summary}):\n{summary_text}\n\n"
            f"Open Issues:\n{open_issues_str}\n\n"
            f"Recent messages:\n{message_str}"
        )
        return context

    def get_last_message(self):
        """Get the last message in the thread"""
        if self.messages:
            return self.messages[-1]
        return None
