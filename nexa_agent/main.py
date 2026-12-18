from nexa_agent.config import AGENT_NAME
from nexa_agent.core.memory import initialize, remember, history
from nexa_agent.core.engine import NexaEngine

def main():
    initialize()
    engine = NexaEngine()

    print(f"{AGENT_NAME} Agent started.")
    print("Type 'help' for available commands. Type 'exit' to quit.")

    while True:
        try:
            message = input("\nYou: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nNexa stopped.")
            break

        if message.lower() in {"exit", "quit"}:
            break

        remember("user", message)
        result = engine.understand(message)

        if result["action"] == "help":
            reply = (
                "I can understand status, list accounts, list recipients, "
                "and prepare individual or bulk messaging actions."
            )
        elif result["action"] == "status":
            reply = "Nexa Agent is running."
        elif result["action"] == "accounts":
            reply = "WhatsApp account integration is the next module."
        elif result["action"] == "recipients":
            reply = "Recipient management is the next module."
        elif result["action"] == "cancel":
            reply = "No pending action in this standalone console."
        elif result["action"] in {"send", "broadcast"}:
            reply = (
                "I understood the requested action. "
                "The WhatsApp execution tool has not been connected yet."
            )
            print("Action:", result)
        else:
            reply = "I don't understand that instruction yet. Try 'help'."

        remember("assistant", reply)
        print(f"{AGENT_NAME}: {reply}")

if __name__ == "__main__":
    main()
