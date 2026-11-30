"""Compile the actual macOS window layout and check the separate chat panel."""
import platform
import shutil
import subprocess
from pathlib import Path

import pytest


def test_chat_panel_avoids_pet_and_screen_edges(tmp_path):
    if platform.system() != 'Darwin' or not shutil.which('swiftc'):
        pytest.skip('AppKit requires macOS and the Swift compiler')
    source = Path('desktop/macos/MiliPet.swift').read_text().split('final class PetPanel:')[0]
    source += '''
let screen = NSRect(x:0,y:0,width:1440,height:900)
let pets = [NSRect(x:1285,y:20,width:155,height:175),
            NSRect(x:0,y:20,width:155,height:175),
            NSRect(x:1285,y:725,width:155,height:175),
            NSRect(x:0,y:725,width:155,height:175),
            NSRect(x:650,y:350,width:155,height:175)]
for pet in pets {
    let chat = petChatFrame(pet:pet,screen:screen)
    precondition(chat.minX >= screen.minX && chat.maxX <= screen.maxX)
    precondition(chat.minY >= screen.minY && chat.maxY <= screen.maxY)
    precondition(!chat.intersects(pet))
}
let other = NSRect(x:-1440,y:0,width:1440,height:900)
let chat = petChatFrame(pet:NSRect(x:-155,y:20,width:155,height:175),screen:other)
precondition(chat.maxX <= other.maxX && chat.minX >= other.minX)
print("separate chat window edge checks passed")
'''
    script = tmp_path/'main.swift'
    script.write_text(source)
    result = subprocess.run(['swiftc', str(script), '-o', str(tmp_path/'check'), '-framework', 'AppKit', '-framework', 'WebKit'], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    result = subprocess.run([str(tmp_path/'check')], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
