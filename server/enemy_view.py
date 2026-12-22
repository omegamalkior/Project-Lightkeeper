"""Optional top-down viewer for the local patrol. Draws only geometric markers."""
import math
import time
import tkinter as tk

from enemy import Encounter


class Arena:
    def __init__(self, root, patrol):
        self.patrol = patrol
        self.keys = set()
        self.paused = False
        self.world = Encounter(patrol)
        root.title("Lightkeeper  /  Patrol test")
        root.minsize(680, 500)
        self.canvas = tk.Canvas(root, width=970, height=680, bg="#0a121c",
                                highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        points = (patrol.start, self.world.player.position) + patrol.route
        self.left = min(p[0] for p in points) - 8
        self.right = max(p[0] for p in points) + 5
        self.top = min(p[2] for p in points) - 7
        self.bottom = max(p[2] for p in points) + 7
        root.bind("<KeyPress>", self.press)
        root.bind("<KeyRelease>", lambda e: self.keys.discard(e.keysym.lower()))
        root.bind("<FocusOut>", self.blur)
        root.bind("<Escape>", lambda e: root.destroy())
        self.canvas.bind("<Button-1>", self.fire)
        self.accumulator = 0.
        self.previous = time.monotonic()
        self.tick()

    def press(self, event):
        key = event.keysym.lower()
        if key == "r":
            self.world = Encounter(self.patrol)
            self.paused = False
            self.keys.clear()
        elif key == "space" and key not in self.keys:
            self.paused = not self.paused
        self.keys.add(key)

    def blur(self, event):
        self.keys.clear()
        self.paused = True

    def transform(self):
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        scale = max(1., min((width-36)/(self.right-self.left),
                            (height-180)/(self.bottom-self.top)))
        return (width - scale*(self.left+self.right))/2, (height - scale*(self.top+self.bottom))/2, scale

    def fire(self, event):
        if self.paused or self.world.over:
            return
        ox, oy, scale = self.transform()
        aim = (event.x-ox)/scale, (event.y-oy)/scale
        self.world.shoot(self.world.last_shot+1, aim)

    def tick(self):
        now = time.monotonic()
        if not self.paused and not self.world.over:
            self.accumulator += min(.25, now-self.previous)
            dx = int(bool(self.keys & {"right", "d"})) - int(bool(self.keys & {"left", "a"}))
            dz = int(bool(self.keys & {"down", "s"})) - int(bool(self.keys & {"up", "w"}))
            while self.accumulator >= self.world.dt:
                self.world.step((dx, dz))
                x, y, z = self.world.player.position
                self.world.player.position = (min(self.right, max(self.left, x)), y,
                                              min(self.bottom, max(self.top, z)))
                self.accumulator -= self.world.dt
        self.previous = now
        self.draw()
        self.canvas.after(16, self.tick)

    def draw(self):
        board, world = self.canvas, self.world
        width, height = board.winfo_width(), board.winfo_height()
        if width <= 1 or height <= 1:
            return
        board.delete("all")
        ox, oy, scale = self.transform()
        ice, gold, red = "#5de6d7", "#ffc671", "#ff7c69"

        def screen(p):
            return ox+p[0]*scale, oy+p[2]*scale

        def label(x, y, text, color="#e9f2f7", size=10, anchor="center"):
            board.create_text(x, y, text=text, fill=color, anchor=anchor,
                              font=("Segoe UI", size, "bold"))

        def circle(x, y, r, **opts):
            board.create_oval(x-r, y-r, x+r, y+r, **opts)

        def meter(actor, x, y, name, color):
            label(x, y, name, color, 10, "w")
            label(x+192, y, f"{actor.hp:g} HP   {actor.shield:g} SH", anchor="e")
            for offset, length, tint, thickness in [(17, actor.hp/100, color, 6),
                                                     (26, actor.shield/25, "#88c9ff", 3)]:
                board.create_line(x, y+offset, x+192, y+offset, fill="#243842", width=thickness)
                if length:
                    board.create_line(x, y+offset, x+192*length, y+offset, fill=tint, width=thickness)

        left, top = ox+self.left*scale, oy+self.top*scale
        right, bottom = ox+self.right*scale, oy+self.bottom*scale
        board.create_rectangle(left, top, right, bottom, fill="#102231", outline="#294553")
        for i in range(1, math.ceil((self.right-self.left)/2)):
            board.create_line(left+2*i*scale, top, left+2*i*scale, bottom, fill="#173140")
        for i in range(1, math.ceil((self.bottom-self.top)/2)):
            board.create_line(left, top+2*i*scale, right, top+2*i*scale, fill="#173140")
        route = [screen(p) for p in self.patrol.route]
        board.create_line(*route, route[0], fill="#d9a868", dash=(5, 5), width=2)
        for i, (x, y) in enumerate(route, 1):
            circle(x, y, 4, fill=gold, outline="")
            label(x, y-14, str(i), gold, 9)

        ex, ey = screen(world.enemy.position)
        px, py = screen(world.player.position)
        if world.state == "patrol":
            circle(ex, ey, world.detect*scale, outline="#b68f5e", dash=(4, 6), width=2)
        elif world.state == "windup":
            radius = world.reach*scale
            circle(ex, ey, radius, outline=red, width=3)
            board.create_arc(ex-radius, ey-radius, ex+radius, ey+radius, start=90,
                             extent=-359*(1-world.timer/world.windup), style="arc",
                             outline="#ffdfb0", width=6)
        if world.enemy.hp:
            circle(ex, ey, world.radius*scale, fill="#972e35", outline=red, width=2)
            r = world.radius*scale*.65
            board.create_polygon(ex-r, ey-r, ex, ey-r*.26, ex+r, ey-r, ex, ey+r, fill="#ffdfb0")
        if world.player.hp:
            circle(px, py, .54*scale, fill="#10655e", outline=ice, width=2)
            circle(px, py, .2*scale, fill=ice, outline="")
            if world.reload:
                label(px, py+25, "RELOAD", ice, 8)
        meter(world.player, 24, 25, "YOU", ice)
        meter(world.enemy, width-216, 25, "ENEMY", red)
        label(width/2, 24, "OFFLINE   /   ONE PATROL", "#93adbb", 9)
        label(width/2, 51, "PAUSED" if self.paused else world.state.upper(),
              red if world.state == "windup" else gold, 14)
        label(width/2, height-57, "Space to resume" if self.paused else world.last_event, size=13)
        label(width/2, height-24, "WASD   Move      Click enemy   Fire      Space   Pause      R   Reset      Esc   Exit",
              "#abc4cf")


def play(patrol):
    root = tk.Tk()
    Arena(root, patrol)
    root.mainloop()
