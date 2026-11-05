import asyncio
from backend.integrations.email_service import (
    send_welcome,
    send_transaction_update,
    send_escrow_notification,
    send_contract_ready,
)


async def main():
    print("--- Test 1: Welcome ---")
    print(await send_welcome("test@example.com", "علی احمد", "user-1"))

    print("\n--- Test 2: Transaction ---")
    print(await send_transaction_update(
        "test@example.com", "user-1", "txn_001", "funded", 500000, "USD"
    ))

    print("\n--- Test 3: Escrow ---")
    print(await send_escrow_notification(
        "test@example.com", "user-1", "txn_001", "held", 500000, "USD"
    ))

    print("\n--- Test 4: Contract ---")
    print(await send_contract_ready(
        "test@example.com", "user-1", "txn_001", "con_001",
        "https://orbit.app/contracts/con_001.pdf"
    ))

    print("\n--- Test 5: Invalid URL (should fail) ---")
    print(await send_contract_ready(
        "test@example.com", "user-1", "txn_001", "con_001",
        "javascript:alert(1)"
    ))


if __name__ == "__main__":
    asyncio.run(main())