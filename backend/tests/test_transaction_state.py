# File: backend/tests/test_transaction_state.py
# Purpose: State machine tests (9-state Enum API)
# Version: 3.0.0

import pytest
from backend.services.transaction_state import (
    TransactionState, TERMINAL_STATES, next_states,
    can_transition, assert_transition, is_terminal,
    InvalidTransitionError,
)

ALL_STATES = {
    "CREATED", "ACCEPTED", "FUNDED", "SHIPPED", "DELIVERED",
    "RELEASED", "DISPUTED", "REFUNDED", "CANCELLED",
}


def test_enum_has_nine_states():
    assert set(TransactionState.__members__.keys()) == ALL_STATES


def test_terminal_states_set():
    assert set(s.name for s in TERMINAL_STATES) == {"RELEASED", "REFUNDED", "CANCELLED"}


def test_next_states_created():
    assert "ACCEPTED" in set(s.name for s in next_states(TransactionState.CREATED))


def test_next_states_accepted():
    assert "FUNDED" in set(s.name for s in next_states(TransactionState.ACCEPTED))


def test_next_states_released_is_terminal():
    assert len(next_states(TransactionState.RELEASED)) == 0


def test_next_states_refunded_is_terminal():
    assert len(next_states(TransactionState.REFUNDED)) == 0


def test_next_states_cancelled_is_terminal():
    assert len(next_states(TransactionState.CANCELLED)) == 0


def test_transition_created_to_accepted_allowed():
    assert_transition(TransactionState.CREATED, TransactionState.ACCEPTED)


def test_transition_released_to_funded_blocked():
    with pytest.raises(InvalidTransitionError):
        assert_transition(TransactionState.RELEASED, TransactionState.FUNDED)


def test_can_transition_returns_bool():
    assert can_transition(TransactionState.CREATED, TransactionState.ACCEPTED) is True
    assert can_transition(TransactionState.RELEASED, TransactionState.FUNDED) is False


def test_is_terminal_helper():
    assert is_terminal(TransactionState.RELEASED) is True
    assert is_terminal(TransactionState.CREATED) is False
