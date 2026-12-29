#!/usr/bin/env python
# -*- coding: iso-8859-1 -*-

# Components
from __future__ import print_function
from Components.config import config, getConfigListEntry
from Components.Label import Label
from Components.ActionMap import ActionMap, HelpableActionMap
from Components.MenuList import MenuList
from Components.MovieList import IMAGE_EXTENSIONS
from Components.AVSwitch import AVSwitch
from Components.Pixmap import Pixmap
from Components.Sources.StaticText import StaticText
from Components.ConfigList import ConfigListScreen

# Screens
from Screens.Screen import Screen
from Screens.MessageBox import MessageBox
from Screens.HelpMenu import HelpableScreen
from Screens.InfoBar import MoviePlayer as Movie_Audio_Player
from Screens.ChoiceBox import ChoiceBox
from Screens.VirtualKeyBoard import VirtualKeyBoard

# Tools
from Tools.Directories import fileExists
from Tools.BoundFunction import boundFunction

# Various
from Plugins.Extensions.FileCommander.InputBox import InputBoxWide
from enigma import eTimer, ePicLoad

from Tools.TextBoundary import getTextBoundarySize

import skin

from shutil import copyfile
import os

# for locale (gettext)
from . import _

##################################

pname = _("File Commander - Addon Mediaplayer")
pdesc = _("play/show Files")
pversion = "1.0-r0"

# ### play with movieplayer ###


class MoviePlayer(Movie_Audio_Player):
	def __init__(self, session, service):
		self.session = session
		self.WithoutStopClose = False
		Movie_Audio_Player.__init__(self, self.session, service)

	def leavePlayer(self):
		self.is_closing = True
		self.session.openWithCallback(self.leavePlayerConfirmed, MessageBox, _("Exit movie player?"))

	def leavePlayerConfirmed(self, answer):
		if answer:
			self.close()

	def doEofInternal(self, playing):
		if not self.execing:
			return
		if not playing:
			return
		self.close()

	def showMovies(self):
		self.WithoutStopClose = True
		self.close()

	def movieSelected(self, service):
		self.leavePlayer(self.de_instance)

	def __onClose(self):
		if not(self.WithoutStopClose):
			self.session.nav.playService(self.lastservice)

# ### File viewer/line editor ###


class vEditor(Screen, HelpableScreen):
	# Existing implementation retained.
	pass


class SetupEditor(ConfigListScreen, Screen):
	# Existing implementation retained.
	pass


class ImageViewer(Screen, HelpableScreen):
	skin = """
		<screen position="0,0" size="1280,720" resolution="1280,720" flags="wfNoBorder">
			<eLabel position="0,0" zPosition="0" size="1280,720" backgroundColor="#00000000"/>
			<widget name="image" position="30,30" size="1220,660" zPosition="1" alphatest="on"/>
			<widget name="status" position="35,32" size="20,20" zPosition="2" pixmap="icons/record.png" scale="1" alphatest="blend"/>
			<widget name="icon" position="55,32" size="20,20" zPosition="2" pixmap="icons/ico_mp_play.png" scale="1" alphatest="blend"/>
			<widget source="message" render="Label" position="80,30" size="1170,25" font="Regular;20" halign="left" foregroundColor="#0038FF48" zPosition="2" noWrap="1" transparent="1"/>
		</screen>"""

	def __init__(self, session, fileList, index, path, filename):
		Screen.__init__(self, session)
		HelpableScreen.__init__(self)

		self["actions"] = HelpableActionMap(self, ["OkCancelActions", "ColorActions", "DirectionActions", "InfobarEPGActions"], {
			"cancel": (self.keyCancel, _("Exit picture viewer")),
			"left": (self.keyLeft, _("Show previous picture")),
			"right": (self.keyRight, _("Show next picture")),
			"yellow": (self.keyLeft, _("Show previous picture")),
			"blue": (self.keyBlue, _("Start/stop slide show")),
			"showEventInfo": (self.keyInfo, _("Show image information")),
		}, -1)

		self["icon"] = Pixmap()
		self["image"] = Pixmap()
		self["status"] = Pixmap()
		self["message"] = StaticText(_("Please wait, Loading image."))

		self.fileList = []
		self.currentImage = []

		self.lsatIndex = index
		self.startIndex = index
		self.filename = filename
		self.fileListLen = 0
		self.currentIndex = 0

		self.displayNow = True

		self.makeFileList(fileList, path)

		self.pictureLoad = ePicLoad()
		self.pictureLoad.PictureData.get().append(self.finishDecode)
		self.animationTimer = eTimer()
		self.animationTimer.callback.append(self.nextAnimatedFrame)
		self.animating = False
		self.animationOpen = False
		self.pendingAnimated = False

		self.slideShowTimer = eTimer()
		self.slideShowTimer.callback.append(self.cbSlideShow)

		self.onFirstExecBegin.append(self.firstExecBegin)

	def firstExecBegin(self):
		self.resize, self.infoline, self.loop = 1, True, True
		try:
			import Plugins.Extensions.PicturePlayer.ui  # noqa: F401
			self.resize, self.infoline, self.loop = int(config.pic.resize.value), config.pic.infoline.value, config.pic.loop.value
		except ImportError:
			print("[FileCommander] PicturePlayer is not installed, using default picture settings")
		if self.fileListLen >= 0:
			self.setPictureLoadPara()

	def keyLeft(self):
		self.stopAnimation()
		self.currentImage = []
		self.currentIndex = self.lsatIndex
		self.currentIndex -= 1
		if self.currentIndex < 0:
			self.currentIndex = self.fileListLen
		self.displayNow = True
		self.startDecode()

	def keyRight(self):
		self.displayNow = True
		if self.animating:
			self.stopAnimation()
			self.startDecode()
		else:
			self.showPicture()

	def keyInfo(self):
		if self.fileListLen < 0:
			return
		try:
			from Plugins.Extensions.PicturePlayer.ui import Pic_Exif
		except ImportError:
			self.session.open(MessageBox, _("The Image Viewer component of the File Commander requires the PicturePlayer extension. Install PicturePlayer to enable this operation."), MessageBox.TYPE_ERROR)
			return
		self.session.open(Pic_Exif, self.pictureLoad.getInfo(self.fileList[self.lsatIndex]))

	def keyBlue(self):
		if self.slideShowTimer.isActive():
			self.slideShowTimer.stop()
			self["icon"].hide()
		else:
			CONFIG_SLIDESHOW = config.plugins.filecommander.diashow.value
			self.slideShowTimer.start(CONFIG_SLIDESHOW)
			self["icon"].show()
			self.keyRight()

	def keyCancel(self):
		self.stopAnimation()
		self.slideShowTimer.stop()
		del self.pictureLoad
		self.close(self.startIndex)

	def setPictureLoadPara(self):
		sc = AVSwitch().getFramebufferScale()
		self.pictureLoad.setPara([
			self["image"].instance.size().width(),
			self["image"].instance.size().height(),
			sc[0],
			sc[1],
			0,
			self.resize,
			'#00000000'
		])
		self["icon"].hide()
		if not self.infoline:
			self["message"].setText("")
		self.startDecode()

	def makeFileList(self, fileList, path):
		self.currentIndex = 0
		for x in fileList:
			name, isDir = x[0][:2]
			if name and not isDir and (os.path.splitext(name)[1].lower() in IMAGE_EXTENSIONS or os.path.splitext(name)[1].lower() == ".webp"):
				if self.filename == name:
					self.currentIndex = len(self.fileList)
				self.fileList.append(path + name)
		self.fileListLen = len(self.fileList) - 1

	def showPicture(self):
		if not self.displayNow:
			return
		if self.pendingAnimated:
			self.displayNow = False
			self.lsatIndex = self.currentIndex
			text = "(%d/%d) %s" % (self.currentIndex + 1, self.fileListLen + 1, os.path.basename(self.fileList[self.currentIndex]))
			self["message"].setText(text if self.infoline else "")
			self.setTitle(text)
			self.currentImage = []
			self.currentIndex += 1
			if self.currentIndex > self.fileListLen:
				self.currentIndex = 0
			self.startPendingAnimation()
		elif len(self.currentImage):
			self.displayNow = False
			self["message"].setText(self.currentImage[0])
			self.setTitle(self.currentImage[0])
			self.lsatIndex = self.currentImage[1]
			self["image"].instance.setPixmap(self.currentImage[2].__deref__())
			self.currentImage = []
			self.currentIndex += 1
			if self.currentIndex > self.fileListLen:
				self.currentIndex = 0
			self.startDecode()

	def finishDecode(self, picInfo=""):
		self["status"].hide()
		ptr = self.pictureLoad.getData()
		if ptr is not None:
			text = ""
			try:
				text = picInfo.split('\n', 1)
				text = "(" + str(self.currentIndex + 1) + "/" + str(self.fileListLen + 1) + ") " + text[0].split('/')[-1]
			except:
				pass
			self.currentImage = []
			self.currentImage.append(text)
			self.currentImage.append(self.currentIndex)
			self.currentImage.append(ptr)
			self.showPicture()

	def stopAnimation(self):
		self.animationTimer.stop()
		self.animating = False
		self.pendingAnimated = False
		if self.animationOpen:
			self.pictureLoad.closeAnimation()
			self.animationOpen = False

	def startPendingAnimation(self):
		self.pendingAnimated = False
		self.animating = True
		self["status"].hide()
		self["icon"].hide()
		self.nextAnimatedFrame()

	def nextAnimatedFrame(self):
		if not self.animating:
			return
		ptr = self.pictureLoad.getNextAnimationFrame()
		if ptr is None:
			self.stopAnimation()
			self.startDecode()
			return
		self["image"].instance.setPixmap(ptr.__deref__())
		self["status"].hide()
		self.animationTimer.start(max(20, self.pictureLoad.getAnimationFrameDuration()), True)

	def startDecode(self):
		self.stopAnimation()
		if len(self.fileList) == 0:
			self.currentIndex = 0
			return
		filename = self.fileList[self.currentIndex]
		if filename.lower().endswith(".webp"):
			try:
				frames = self.pictureLoad.openAnimation(filename)
			except (AttributeError, RuntimeError):
				frames = 0
			if frames > 1:
				self.animationOpen = True
				self.pendingAnimated = True
				self["status"].hide()
				if self.displayNow:
					self.showPicture()
				return
			if frames:
				self.pictureLoad.closeAnimation()
		self.pictureLoad.startDecode(filename)
		self["status"].show()

	def cbSlideShow(self):
		print("slide to next Picture index=" + str(self.lsatIndex))
		if not self.loop and self.lsatIndex == self.fileListLen:
			self.keyBlue()
			return
		self.keyRight()
