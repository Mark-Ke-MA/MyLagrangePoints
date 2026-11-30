from pathlib import Path
import unittest
from unittest.mock import patch

from lagrange_runtime import runtime
from lagrange_runtime.gui_instance import matches


class GuiIdentityTests(unittest.TestCase):
    def setUp(self):
        self.app=Path('/Applications/ChatGPT.app')
        self.process=str(self.app/'Contents/MacOS/ChatGPT')

    def test_untagged_system_and_tagged_instances_are_distinct(self):
        commands=[(self.process,None),(self.process+' --user-data-dir=/pathway/gui','/pathway/gui'),
                  (self.process+' --user-data-dir=/lab/gui','/lab/gui')]
        for command,identity in commands:
            for selected in (None,'/pathway/gui','/lab/gui'):
                self.assertEqual(matches(command,[self.app],selected),identity==selected)

    def test_separate_argument_form_is_recognized(self):
        self.assertTrue(matches(self.process+' --user-data-dir /pathway/gui',[self.app],'/pathway/gui'))
        self.assertFalse(matches(self.process+' --user-data-dir /pathway/gui',[self.app]))

    def test_helpers_and_unrelated_apps_are_excluded(self):
        for command in (self.process+' --type=renderer',self.process+' --type=gpu-process',
                        '/Applications/Other.app/Contents/MacOS/ChatGPT'):
            self.assertFalse(matches(command,[self.app]))

    def test_malformed_or_duplicate_arguments_do_not_match(self):
        for command in ('"broken',self.process+' --user-data-dir',
                        self.process+' --user-data-dir=/pathway/gui --user-data-dir=/other'):
            self.assertFalse(matches(command,[self.app],'/pathway/gui'))
            self.assertFalse(matches(command,[self.app]))

    def test_other_gui_does_not_satisfy_running_check(self):
        with patch.object(runtime.subprocess,'check_output',return_value=self.process+' --user-data-dir=/pathway/gui\n') as ps:
            self.assertFalse(runtime.gui_is_running({'runtime':{}}))
            ps.assert_called_once_with(['/bin/ps','-axo','command='],text=True)

    def test_own_gui_is_detected_alongside_other_gui(self):
        listing=self.process+' --user-data-dir=/pathway/gui\n'+self.process+'\n'
        with patch.object(runtime.subprocess,'check_output',return_value=listing):
            self.assertTrue(runtime.gui_is_running({'runtime':{}}))


if __name__=='__main__':unittest.main()
