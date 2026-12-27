"""Run with python -I tools/test_trove_cards.py. Synthetic cards only."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
with patch.dict(sys.modules, {name: Mock() for name in "bounties combat gate handbook prologue season".split()}):
    import research


class Deck(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.session.trove.data, self.session.trove.lesson = 1, None
        self.session.abilities.known = {"SkillLite_skillData": {14: {}}}
        self.write = self.session.abilities.set
        self.deck = research.Research(self.session)
        self.deck.state = Mock(return_value={
            "deck": 0, "level": 5, "cards": [1, 2, 3],
            "decks": [{"cards": [1, 2, 0, 0]}, {"cards": [2, 3, 0, 0]}]})
        rows = {"1": {"addSkills": [11, 14, 15, 16]}, "2": {"addSkills": [12]}, "3": {"addSkills": [13]}}
        info = {str(i): {"SkillID": i} for i in range(11, 16)}
        info["15"]["FireType"] = 0
        self.tables = {"TroveCardData": rows, "SkillLite/SkillInfo": info}
        research.combat.table.side_effect = self.tables.get
        research.prologue.skills.side_effect = lambda ids: {
            "SkillLite_skillData": {i: {"skillID": i} for i in [*ids, 999]}, "Slot_slotData": {0: {}}}

    def test_change_and_leave(self):
        self.deck.sync_cards()
        self.deck.sync_cards()
        self.deck.choose(1)
        self.deck.sync_cards(leaving=True)
        self.assertEqual(self.write.call_args_list, [
            call("SkillLite_skillData", 11, value={"skillID": 11}),
            call("SkillLite_skillData", 12, value={"skillID": 12}),
            call("SkillLite_skillData", 11, value=None),
            call("SkillLite_skillData", 13, value={"skillID": 13}),
            call("SkillLite_skillData", 12, value=None),
            call("SkillLite_skillData", 13, value=None)])

    def test_edit(self):
        self.deck.sync_cards()
        self.write.reset_mock()
        self.deck.put(1, 0, 0)
        self.deck.put(0, 0, 0)
        self.write.assert_called_once_with("SkillLite_skillData", 11, value=None)

    def test_tutorial_and_missing_tables(self):
        self.session.trove.lesson = True
        self.deck.sync_cards()
        self.session.trove.lesson = None
        self.tables["TroveCardData"].clear()
        self.deck.sync_cards()
        self.write.assert_not_called()

    def test_weapon_takes_ownership(self):
        self.deck.sync_cards()
        self.session.abilities.known["SkillLite_skillData"][11] = {}
        self.write.reset_mock()
        self.deck.sync_cards(leaving=True)
        self.write.assert_called_once_with("SkillLite_skillData", 12, value=None)


if __name__ == "__main__":
    unittest.main()
