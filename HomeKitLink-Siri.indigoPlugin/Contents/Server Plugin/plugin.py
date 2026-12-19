#! /usr/bin/env python3.10
# -*- coding: utf-8 -*-

"""
Author: GlennNZ

"""

try:
    import indigo
except:
    pass

import preflight  # This runs the dependency checks immediately upon import
import os
from os import path
from pathlib import Path

import asyncio
import threading
import subprocess
import traceback
import webbrowser
import random

import tempfile
from glob import glob
import ifaddr
from ipaddress import IPv4Address, IPv6Address, ip_address
from queue import Queue, Empty

import logging
from logging.handlers import TimedRotatingFileHandler

import socket

try:
    import requests
except:
    pass

import time as t
import datetime
import re
import platform
import sys

import urllib
import colorsys
import logging

import xml.dom.minidom
import random
import shutil
from os import listdir
from os.path import isfile, join
from pyhap.accessory import Accessory, Bridge
from pyhap.accessory_driver import AccessoryDriver
from pyhap.iid_manager import HomeIIDManager, AccessoryIIDStorage
from zeroconf.asyncio import AsyncZeroconf, IPVersion, Zeroconf, InterfaceChoice

from packaging import version
from homekitlink_ffmpeg import get_ffmpeg_binary

try:
    import indigo
except:
    pass

try:
    import pydevd_pycharm
    pydevd_pycharm.settrace('localhost', port=5678, stdoutToServer=True, stderrToServer=True, suspend=False)
except:
    pass

from HomeKitDevices import HomeAccessory, HomeDriver, HomeBridge

import HKSecuritySystem
import HomeKitDevices
import HKAdaptiveLighting
import HKConstants
import HKDevicesCamera
HKSV_CAMERA_SUBTYPES = ("BlueIrisCamera", "SecuritySpyCamera", "UniFiProtectCamera")
import HKDevicesCameraSecuritySpy
import HKDevicesCameraUniFi
import HKThermostat
import HKCameraControl
import HKTalkStream
import HKutils

_HAS_IPV6 = hasattr(socket, "AF_INET6")
MAX_NAME_LENGTH = 64
MAX_SERIAL_LENGTH = 64
MAX_MODEL_LENGTH = 64
MAX_VERSION_LENGTH = 64
MAX_MANUFACTURER_LENGTH = 64

################################################################################
# New Indigo Log Handler - display more useful info when debug logging
# update to python3 changes
################################################################################
class IndigoLogHandler(logging.Handler):
    def __init__(self, display_name, level=logging.NOTSET):
        super().__init__(level)
        self.displayName = display_name

    def emit(self, record):
        """ not used by this class; must be called independently by indigo """
        logmessage = ""
        try:
            levelno = int(record.levelno)
            is_error = False
            is_exception = False
            if self.level <= levelno:  ## should display this..
                if record.exc_info !=None:
                    is_exception = True
                if levelno == 5:	# 5
                    logmessage = '({}:{}:{}): {}'.format(path.basename(record.pathname), record.funcName, record.lineno, record.getMessage())
                elif levelno == logging.DEBUG:	# 10
                    logmessage = '({}:{}:{}): {}'.format(path.basename(record.pathname), record.funcName, record.lineno, record.getMessage())
                elif levelno == logging.INFO:		# 20
                    logmessage = record.getMessage()
                elif levelno == logging.WARNING:	# 30
                    logmessage = record.getMessage()
                elif levelno == logging.ERROR:		# 40
                    logmessage = '({}: Function: {}  line: {}):    Error :  Message : {}'.format(path.basename(record.pathname), record.funcName, record.lineno, record.getMessage())
                    is_error = True
                if is_exception:
                    logmessage = '({}: Function: {}  line: {}):    Exception :  Message : {}'.format(path.basename(record.pathname), record.funcName, record.lineno, record.getMessage())
                    indigo.server.log(message=logmessage, type=self.displayName, isError=is_error, level=levelno)
                    if record.exc_info !=None:
                        etype,value,tb = record.exc_info
                        tb_string = "".join(traceback.format_tb(tb))
                        indigo.server.log(f"Traceback:\n{tb_string}", type=self.displayName, isError=is_error, level=levelno)
                        indigo.server.log(f"Error in plugin execution:\n\n{traceback.format_exc(30)}", type=self.displayName, isError=is_error, level=levelno)
                    indigo.server.log(f"\nExc_info: {record.exc_info} \nExc_Text: {record.exc_text} \nStack_info: {record.stack_info}",type=self.displayName, isError=is_error, level=levelno)
                    return
                indigo.server.log(message=logmessage, type=self.displayName, isError=is_error, level=levelno)
        except Exception as ex:
            indigo.server.log(f"Error in Logging: {ex}",type=self.displayName, isError=is_error, level=levelno)

################################################################################
# Use uniqueQueue to avoid multiple camera images pending
################################################################################
class UniqueQueue(Queue):
    def put(self, item, block=False, timeout=None):
        if item not in self.queue:  # fix join bug
            Queue.put(self, item, block, timeout)
    def _init(self, maxsize):
        self.queue = set()
    def _put(self, item):
        self.queue.add(item)
    def _get(self):
        return self.queue.pop()
################################################################################
class IndigoZeroconf(Zeroconf):
    """Zeroconf that cannot be closed."""
    def close(self) -> None:
        """Fake method to avoid integrations closing it."""
    indigo_close = Zeroconf.close

class IndigoAsyncZeroconf(AsyncZeroconf):
    """Indigo version of AsyncZeroconf."""
    async def async_close(self) -> None:
        """Fake method to avoid bridges closing it."""
    indigo_async_close = AsyncZeroconf.async_close

################################################################################
class Plugin(indigo.PluginBase):
    def __init__(self, pluginId, pluginDisplayName, pluginVersion, pluginPrefs):
        indigo.PluginBase.__init__(self, pluginId, pluginDisplayName, pluginVersion, pluginPrefs)
        self.packages_installed = False
        ################################################################################
        # Setup Logging
        ################################################################################
        self.logger.setLevel(logging.DEBUG)
        try:
            self.logLevel = int(self.pluginPrefs["showDebugLevel"])
            self.fileloglevel = int(self.pluginPrefs["showDebugFileLevel"])
        except:
            self.logLevel = logging.INFO
            self.fileloglevel = logging.DEBUG

        self.logger.removeHandler(self.indigo_log_handler)

        self.indigo_log_handler = IndigoLogHandler(pluginDisplayName, logging.INFO)
        ifmt = logging.Formatter("%(message)s")
        self.indigo_log_handler.setFormatter(ifmt)
        self.indigo_log_handler.setLevel(self.logLevel)
        self.logger.addHandler(self.indigo_log_handler)

        pfmt = logging.Formatter('%(asctime)s.%(msecs)03d\t%(levelname)s\t%(name)s.%(funcName)s:\t%(message)s', datefmt='%Y-%m-%d %H:%M:%S')
        self.plugin_file_handler.setFormatter(pfmt)
        self.plugin_file_handler.setLevel(self.fileloglevel)

        logging.getLogger("zeroconf").addHandler(self.plugin_file_handler)

        ################################################################################
        # Finish Logging changes
        ################################################################################

        self.logger.debug(u"logLevel = " + str(self.logLevel))
        self.reStartBRIDGE = False
        self.portsinUse = set()

        '''
        Okay - naming dataset
        self.device_list = is set of all devices that seemed to be marked for publishing to Homekit.  Every one. From the device pluginprops HomeKit_publish
        self.device_list_internal = is list of dicts - including HomeKit accessory class object reference for all RUNNING devices with Turned on bridges
        Issue here is some bridges disabled etc.. so this list only includes up and going HomeKit accessories
        Finally:
        self_device_list_internal_idonly = should be the same as above, exactly, but only ID numbers.  Faster checking against deviceUpdate match, probably only
        picoseconds - but still..
        Menu item Show internal List published the results of 2 of these to to log.
        '''

        ## below not used
        self.driver = None
        self.bridge = None
        ##
        # Thread if Camera accessories, started elsewhere.
        self.cameraSnapShots = threading.Thread(target=self.thread_cameraSnapShots, daemon=True)
        self.device_list = set()
        self.device_list_internal = []
        self.device_list_internal_idonly = []
        self.hksv_by_camera = {}   ## HKSV Recorder: camera device id -> HKSV.HKSVRecording on its running bridge
        self._hksv_last_states = {}
        self._hksv_restarting = set()
        self.pluginStartingUp = True
        self.pluginDisplayName = pluginDisplayName
        self.pluginId = pluginId
        self.pluginVersion = pluginVersion
        self.pluginIndigoVersion = indigo.server.version

        self.pluginPath = os.getcwd()
        self.listofenabledcameras = []
        self.camera_snapShot_Requested_que = UniqueQueue()  # queue.Queue()
        ## Doorbell rings: a fresh snapshot for the ring notification (see _ring_doorbell / wait_ring_snapshot)
        self.snapshot_rang = {}     ## snapshot name: time it rang
        self.snapshot_force = set() ## snapshot names to fetch now, past the refresh limit
        self.snapshot_done = {}     ## snapshot name: time its last fetch finished
        self.count = 0
        self.deviceBridgeNumber = []
        ## Internal list added to at device startup of Devices internal bridge numbering
        ## Saved to device pluginProps
        ## If device deleted -- capture this with deviceupdate and delete all accessory info for this bridge/stop bridge number..
        ## If new device - increment number as long as unique.  Do so in DeviceStart

        self.subTypesSupported = ["HueLightBulb", "Lock", "LightBulb", "MotionSensor", "GarageDoor", "Fan", "TemperatureSensor", "Switch", "Outlet", "OccupancySensor", "ContactSensor", "CarbonDioxideSensor", "BlueIrisCamera"]

        self.homeKitSubTypes = {"service_Switch": [ "Switch", "Fan", "Outlet", "LightBulb", "Valve", "Irrigation", "Faucet", "Showerhead","GarageDoor","Door", "Vacuum", "LawnMower"],
                                "service_Camera": ["BlueIrisCamera", "SecuritySpyCamera", "UniFiProtectCamera"],
                                "service_LockMechanism": ["Lock"],
                                "service_Fanv2": ["Fan"],
                                "service_Outlet": ["Outlet"],
                                "service_LeakSensor": ["LeakSensor"],
                                "service_LightSensor": ["LightSensor"],
                                "service_SmokeSensor": ["SmokeSensor", "CarbonDioxideSensor", "CarbonMonoxideSensor"],
                                "service_GarageDoorOpener": ["GarageDoor", "Door"],
                                "service_MotionSensor": ["MotionSensor", "ContactSensor", "OccupancySensor"],
                                "service_Thermostat": ["Thermostat", "HeaterCooler"],
                                "service_TemperatureSensor": ["TemperatureSensor", "AirQualitySensor"],
                                "service_HumiditySensor": ["HumiditySensor", "AirQualitySensor"],
                                "service_AirQuality": ["AirQualitySensor", "TemperatureSensor", "HumiditySensor", "CarbonDioxideSensor"],
                                "service_Lightbulb": ["LightBulb", "LightBulb_switch"], #, "LightBulb_Adaptive"],
                                "service_WindowCovering" : ["Blind"],
                                "service_Window" : ["Window"],
                                "service_Security" :["Security"],
                                "service_Buttons": ["Buttons"]
                                }

        self.driver_multiple = []
        self.bridge_multiple = []
        self.driverthread_multiple = []
        # delete below once refactored TODO
        self.driverthread = None
        self.prefsUpdated = False
        self.logger.info(u"")

        self.plugin_iidstorage = None

        last_version = str(self.pluginPrefs.get("lastStartedVersion", "") or "")
        new_version = bool(last_version) and last_version != pluginVersion
        self.logger.info("{0:=^130}".format(" {} {} {}  ·  Initializing New Plugin Session ".format(
            "🆕" if new_version else "🏠", pluginDisplayName, pluginVersion)))
        self.ffmpeg_command_line = get_ffmpeg_binary()
        for label, value in self._startup_info(pluginDisplayName, pluginVersion, pluginId):
            self.logger.info("{0:<30} {1}".format(label, value))
        self.pluginprefDirectory = '{}/Preferences/Plugins/com.GlennNZ.indigoplugin.HomeKitLink-Siri'.format(indigo.server.getInstallFolderPath())
        self.adaptive = HKAdaptiveLighting.AdaptiveLighting(self)   ## HomeKitLink Adaptive Lighting devices

        # Change to logging

        self.runningAccessoryCount = 0
        self.debug1 = self.pluginPrefs.get('debug1', False)
        self.debug2 = self.pluginPrefs.get('debug2', False)
        self.debug3 = self.pluginPrefs.get('debug3', False)
        self.debug4 = self.pluginPrefs.get('debug4', False)
        self.debug5 = self.pluginPrefs.get('debug5', False)
        self.debug6 = self.pluginPrefs.get('debug6', False)
        self.debug7 = self.pluginPrefs.get('debug7', False)
        self.debug8 = self.pluginPrefs.get('debug8', False)
        self.debug9 = self.pluginPrefs.get('debug9', False)
        self.debug10 = self.pluginPrefs.get('debug10', False)
        self.debug11 = self.pluginPrefs.get('debug11', False)
        self.debugHKSV = self.pluginPrefs.get('debugHKSV', False)
        HKAdaptiveLighting.set_debug(self.pluginPrefs.get('debugAdaptive', False))
        self.talkEchoSuppress = self.pluginPrefs.get('talkEchoSuppress', False)
        self.talkStreamPort = self._talk_port(self.pluginPrefs.get('talkStreamPort', HKTalkStream.DEFAULT_HTTP_PORT))
        self._set_live_tuning(self.pluginPrefs)
        self._hc_zones = {}   ## main thermostat id -> Heater-Cooler zone device ids (zones show the main unit's mode)
        self._camera_controls = {}   ## control device id -> camera device ids showing it (HKCameraControl)
        self._search_refused = {}   ## bridge dialog: search text a Save was refused for (refused once only)
        self._mirrors = {}   ## source device id -> HomeKitLink Sensor (mirror) device ids
        self._name_refused = set()   ## HomeKitLink devices whose Save was refused once for an empty HomeKit name

        logging.getLogger("zeroconf").setLevel(self.fileloglevel)

        self.previousVersion = self.pluginPrefs.get("previousVersion","0.0.1")
        ## Unquarantine feature removed in 0.8.06 - clear any system password saved by older versions
        if "password" in self.pluginPrefs:
            del self.pluginPrefs["password"]
        self.low_battery_threshold = int(self.pluginPrefs.get("batterylow",20) )

        self.camera_refresh_max_time = int(self.pluginPrefs.get("cameratime",30))
        self.camera_passive_width = int(self.pluginPrefs.get("cameraupdate_width", 720))
        self.camera_passive_time = int(self.pluginPrefs.get("cameraupdate", 30))

        self.debugDeviceid = -3  ## always set this to not on after restart.

        if self.debug3:
            logging.getLogger("Plugin.HomeKit_pyHap").setLevel(logging.DEBUG)
        else:
            logging.getLogger("Plugin.HomeKit_pyHap").setLevel(logging.INFO)

        if self.debug10:
            logging.getLogger("zeroconf").setLevel(logging.DEBUG)
        else:
            logging.getLogger("zeroconf").setLevel(logging.ERROR)

        logging.getLogger("homekit_audio_proxy").addHandler(self.plugin_file_handler)
        logging.getLogger("homekit_audio_proxy").addHandler(self.indigo_log_handler)
        logging.getLogger("homekit_audio_proxy").setLevel(logging.DEBUG)

        self.ffmpeg_lastCommand = []
        self.running_deviceids = []   ## list of running device ids to get list of non running ids

        self.startingPortNumber = int(self.pluginPrefs.get('basePortnumber', 51826))
        self.logClientConnected = self.pluginPrefs.get("logClientConnected", True)

        ip_version = self.pluginPrefs.get('mDNSipversion', "V4Only")
        if ip_version == "ALL":
            self.select_ip_version = IPVersion.All
        elif ip_version == "V4Only":
            self.select_ip_version = IPVersion.V4Only
        elif ip_version == "V6Only":
            self.select_ip_version = IPVersion.V6Only
        else:
            self.select_ip_version = IPVersion.V4Only
            self.logger.warning("Select_IP: Advanced plugin Properties in error, using default, please check plugin Config")
        self.logger.debug(f"mDNS IP version selected:      {self.select_ip_version}")

        interfaces = self.pluginPrefs.get("mDNSinterfaces", "")

        self.logger.debug(f"mDNS Interfaces to use:         {interfaces}")
        self.logger.debug(f"System IPv6 support:           {_HAS_IPV6}")

        # The HAP server is fundamentally IPv4-only:
        #   - get_local_address() uses socket.AF_INET
        #   - audio proxy binds to 127.0.0.1 / 0.0.0.0
        # Home Assistant avoids this by binding their HAP server to ["0.0.0.0", "::"]
        # and using a shared AsyncZeroconf. Since this plugin's server is IPv4-only,
        # IPVersion.V4Only is the correct default — advertising over IPv6 mDNS serves
        # no purpose when the HAP server cannot accept IPv6 connections.
        if self.select_ip_version != IPVersion.V4Only:
            self.logger.info(
                f"mDNS ip_version is {self.select_ip_version} but the HAP server is IPv4-only "
                f"(get_local_address uses AF_INET). IPv6 mDNS advertisements will not be "
                f"reachable. Consider using IPVersion.V4Only unless you have a specific reason."
            )


        if self.select_ip_version == IPVersion.V4Only:
            self.default_listen_address = "0.0.0.0"
        elif self.select_ip_version == IPVersion.V6Only:
            self.default_listen_address = "::"
        else:
            # IPVersion.All – let the driver auto-detect (current behaviour)
            self.default_listen_address = None
        if interfaces == "":
            self.select_interfaces = None
        elif "," in interfaces:
            self.select_interfaces = interfaces.split(",")
            self.logger.debug(f"mDNS Interface List to use: {self.select_interfaces}")
        elif "." in interfaces:
            self.select_interfaces = [interfaces]
        else:
            self.select_interfaces = None
            self.logger.warning("Select_Interface: Advanced plugin Properties in error, using default, please check plugin Config")
        self.logger.debug(f"mDNS Interface List to use: {self.select_interfaces}")
        #self.apple_2p2 = self.pluginPrefs.get('mDNSapple_p2p', False)
        self.apple_2p2 = False
        if self.apple_2p2:
            self.logger.info("You have selected the use of Apple Peer to Peer network")
            self.logger.info("This uses apples Apple Wireless Direct Link for communication between this mac and Home Devices ")
            self.logger.info("This is untested and largely included for full support.")
            self.logger.info("I would not recommend it's usage except in very specific circumstances...")

        self.HAPAdvertised_ipaddress = None
        HAPipaddress = self.pluginPrefs.get('HAPipaddress', "")
        if HAPipaddress == "":
            self.HAPAdvertised_ipaddress = None
        elif "," in HAPipaddress:
            self.HAPAdvertised_ipaddress = HAPipaddress.split(",")
            self.logger.debug(f"HAP interfaces List to use: {self.select_interfaces}")
        elif "." in HAPipaddress or ":" in HAPipaddress:
            self.HAPAdvertised_ipaddress = [HAPipaddress]
        else:
            self.logger.warning(f"HAP Interface to use in error state, using default.  Check Plugin Config advanced settings")
            self.HAPAdvertised_ipaddress = None

        self.HAPServeripaddress = None
        HAPServeripaddress = self.pluginPrefs.get("HAPServeripaddress","")
        if HAPServeripaddress == "":
            self.HAPServeripaddress = None
        else:
            self.HAPServeripaddress = HAPServeripaddress

        if self.HAPAdvertised_ipaddress !=None or self.HAPServeripaddress !=None:
            self.logger.info(f"Using Advanced settings: HAP Server IP {self.HAPServeripaddress} (if NONE will be calculated) with advertised interfaces of: {self.HAPAdvertised_ipaddress}")
            if self.HAPServeripaddress !=None and self.HAPAdvertised_ipaddress!=None:
                if self.HAPServeripaddress not in self.HAPAdvertised_ipaddress:
                    self.logger.warning(f"It would seem that your IP address running HomeKit ({self.HAPServeripaddress}) is not in the advertised IP addresses.  This will likely cause issues, I would suggest you add {self.HAPServeripaddress} to the list of advertised interfaces in advanced config")
        self.logClientConnected = self.pluginPrefs.get("logClientConnected", True)

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    #    self.zc = IndigoZeroconf(ip_version=self.select_ip_version, interfaces=self.select_interfaces,  apple_p2p=self.apple_2p2)
     #   self.logger.debug(f"\nmDNS Self.zc Setup: {self.select_interfaces=} {self.select_ip_version=} {self.apple_2p2=}")
    #    self.async_zeroconf_instance = IndigoAsyncZeroconf(zc=self.zc)

        self.logger.info("{0:<30} {1}".format("🌐 Network:", "mDNS {}, interfaces {}, advertised {}, server IP {}".format(
            str(self.select_ip_version).replace("IPVersion.", ""), self.select_interfaces or "all",
            self.HAPAdvertised_ipaddress or "auto", self.HAPServeripaddress or "auto")))
        self.logger.info(u"{0:=^130}".format(" End Initializing New Plugin  "))

        # try:
        #     if version.parse(pluginVersion) != version.parse(self.previousVersion):
        #         self.logger.info("HomeKitLink Updated Version Detected.  Please run xattr command as below (copy & paste to terminal)")
        #         self.logger.info("")
        #         self.logger.info("{}".format("sudo xattr -rd com.apple.quarantine '" + indigo.server.getInstallFolderPath() + "/" + "Plugins'"))
        #         self.logger.info(u"{0:=^130}".format(" End of Setup "))
        #         self.pluginPrefs['previousVersion']= pluginVersion
        #         #self.pluginPrefs['mDNSipversion'] = "V4Only"
        #         #self.logger.info(f"For this update setting mDNS IP Version to V4Only (strongly recommended)")
        #         #self.select_ip_version = IPVersion.V4Only
        # except:
        #     pass



    def closedPrefsConfigUi(self, valuesDict, userCancelled):
        self.debugLog(u"closedPrefsConfigUi() method called.")
        if self.debug1:
            self.logger.debug(f"valuesDict\n {valuesDict}")
        if userCancelled:
            self.debugLog(u"User prefs dialog cancelled.")
        if not userCancelled:
            self.logLevel = int(valuesDict.get("showDebugLevel", '5'))
            self.fileloglevel = int(valuesDict.get("showDebugFileLevel", '5'))
            self.debug1 = valuesDict.get('debug1', False)
            self.debug2 = valuesDict.get('debug2', False)
            self.debug3 = valuesDict.get('debug3', False)
            self.debug4 = valuesDict.get('debug4', False)
            self.debug5 = valuesDict.get('debug5', False)
            self.debug6 = valuesDict.get('debug6', False)
            self.debug7 = valuesDict.get('debug7', False)
            self.debug8 = valuesDict.get('debug8', False)
            self.debug9 = valuesDict.get('debug9', False)
            self.debug10 = valuesDict.get('debug10', False)
            self.debug11 = valuesDict.get('debug11', False)
            self.debugHKSV = valuesDict.get('debugHKSV', False)
            HKAdaptiveLighting.set_debug(valuesDict.get('debugAdaptive', False))
            self.talkEchoSuppress = valuesDict.get('talkEchoSuppress', False)
            port = self._talk_port(valuesDict.get('talkStreamPort', HKTalkStream.DEFAULT_HTTP_PORT))
            if port != self.talkStreamPort:
                self.talkStreamPort = port
                HKTalkStream.stop_server()   ## the next talk opens it on the new port
            self._set_live_tuning(valuesDict)
            if "HKSV" in sys.modules:   ## only once an HKSV Recorder camera is running
                sys.modules["HKSV"].set_debug(self.debugHKSV)
            self.logClientConnected = valuesDict.get("logClientConnected", True)
            try:
                self.low_battery_threshold = int (valuesDict.get("batterylow",20))
            except ValueError:
                self.low_battery_threshold = 20
                valuesDict['batterylow'] = 20
            try:
                self.camera_refresh_max_time = int (valuesDict.get("cameratime",30))
            except ValueError:
                self.camera_refresh_max_time = 30
                valuesDict['cameratime'] = 30


            try:
                self.debugDeviceid = int(valuesDict.get("debugDeviceid", -3))
            except ValueError:
                self.debugDeviceid = -3

            self.indigo_log_handler.setLevel(self.logLevel)
            self.plugin_file_handler.setLevel(self.fileloglevel)

            if self.debug10:
                logging.getLogger("zeroconf").setLevel(logging.DEBUG)
            else:
                logging.getLogger("zeroconf").setLevel(logging.ERROR)

            if self.debug3:
                logging.getLogger("Plugin.HomeKit_pyHap").setLevel(logging.DEBUG)
            else:
                logging.getLogger("Plugin.HomeKit_pyHap").setLevel(logging.INFO)

            self.logger.debug(u"logLevel = " + str(self.logLevel))
            self.logger.debug(u"User prefs saved.")
            self.logger.debug(u"Debugging on (Level: {0})".format(self.logLevel))
        return True

    # def closedDeviceConfigUi(self, valuesDict, userCancelled, typeId, devId):
    #     self.logger.debug("closedDeviceConfigUI called")
    #     return True
    # Shut 'em down.

    def dict_to_list(self, dic):  ##
        listdicts = []
        for k, v in dic.items():
            if isinstance(v, dict):
                listdicts.append(v)
        return listdicts

    #    ########################################
    #
    # Indigo Device Startup
    #
    ##############################################
    # -=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-
    # This routine returns the UI values for the device configuration screen prior to it
    # being shown to the user; it is sometimes used to setup default values at runtime
    # -=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-=-
    def getDeviceConfigUiValues(self, pluginProps, typeId, devId):
        if self.debug8:
            self.logger.debug(u'Called getDeviceConfigUiValues(self, pluginProps, typeId, devId):')
            self.logger.debug('     ({0}, {1}, {2})'.format(pluginProps, typeId, devId))
        if typeId in ("hkButtons", "hkSensor"):
            values, errors = super(Plugin, self).getDeviceConfigUiValues(pluginProps, typeId, devId)
            published = pluginProps.get("HomeKit_publishDevice", False)
            values["publishBridge"] = str(pluginProps.get("HomeKit_bridgeUniqueID", "")) if published else "none"
            values["homekitName"] = pluginProps.get("homekit-name", "") or pluginProps.get("homekitName", "")
            if typeId == "hkSensor":   ## °F can also be set in a bridge's settings: show the current one
                values["mirrorFahrenheit"] = bool(pluginProps.get("HomeKit_tempSelector", False))
            return (values, errors)
        if typeId == HKAdaptiveLighting.DEVICE_TYPE:
            values, errors = super(Plugin, self).getDeviceConfigUiValues(pluginProps, typeId, devId)
            return (self.adaptive.config_values(values), errors)
        if typeId == "hksvRecorder":
            return super(Plugin, self).getDeviceConfigUiValues(pluginProps, typeId, devId)
        valuesDict = pluginProps
        errorMsgDict = indigo.Dict()

        checkid = pluginProps.get("bridgeUniqueID", "")
        if checkid == "":
            newProps = pluginProps
            deviceidtouse = 0
            try:
                while deviceidtouse == 0:
                    newid = random.randrange(100000, 999999)
                    if int(newid) not in self.deviceBridgeNumber:
                        deviceidtouse = newid
                        break
            except:
                self.logger.exception("Caught in Random Number Generator")
            newProps["bridgeUniqueID"] = int(newid)
            checkid = newid
            pluginProps = newProps
        try:
            indigo.devices[int(devId)].updateStateOnServer(key="uniqueID", value=str(checkid))
        except:
            self.logger.info(f"Error Caught:  Appears {devId} is not a valid device Id.")
            pass
        pluginProps["listSearch"] = ""          ## each time the dialog opens: no search, the whole list
        pluginProps["listSearchApplied"] = ""
        self._search_refused.pop(devId, None)
        self._clear_device_selection(pluginProps)   ## and no device chosen: its options stay hidden until one is
        return super(Plugin, self).getDeviceConfigUiValues(pluginProps, typeId, devId)

    def deviceStartComm(self, device):
        if device.deviceTypeId == HKAdaptiveLighting.DEVICE_TYPE:
            self.adaptive.device_start(device)
            return
        if device.deviceTypeId == "hksvRecorder":
            self._hksv_device_start(device)
            return
        if device.deviceTypeId == "hkButtons":
            device.stateListOrDisplayStateIdChanged()
            return
        if device.deviceTypeId == "hkSensor":
            self._mirror_start(device)
            return
        self.logger.debug(f"{device.name}: Starting {device.deviceTypeId} Device {device.id} ")
        device.stateListOrDisplayStateIdChanged()
        checkid = device.pluginProps.get("bridgeUniqueID", "")
        newProps = device.pluginProps
        self.logger.debug(f"checkid = {checkid} and self.deviceBridgeNumber = {self.deviceBridgeNumber}")

        if checkid == "" or int(checkid) == 99:
            deviceidtouse = 0
            try:
                while deviceidtouse == 0:
                    newid = random.randrange(100000, 999999)  ##update to 9 digits - given busystate saved less likely collusion.
                    if int(newid) not in self.deviceBridgeNumber:
                        deviceidtouse = newid
                        break
            except:
                self.logger.exception("Caught in Random Number Generator")
            newProps["bridgeUniqueID"] = int(newid)
            checkid = newid

        else:
            self.logger.debug("Starting {} HomeKitLink Bridge with Unique Bridge ID {}".format(device.name, checkid))

        if int(checkid) not in self.deviceBridgeNumber:
            self.deviceBridgeNumber.append(int(checkid))

        self.update_deviceList()
        self.create_deviceList_internal()

        device.replacePluginPropsOnServer(newProps)

        device.updateStateOnServer(key="uniqueID", value=str(checkid))
        if device.enabled:
            device.updateStateOnServer(key="Status", value="Starting Up")
            device.updateStateImageOnServer(indigo.kStateImageSel.PowerOff)
            self.startsingleBridge(device, uniqueID=checkid)
            # def startsingleBridge(self, device, uniqueID):
        else:
            device.updateStateOnServer(key="Status", value="Disabled")
            device.updateStateImageOnServer(indigo.kStateImageSel.PowerOff)

    ########################################
    # Indigo Device Startup
    def deviceStopComm(self, device):
        if device.deviceTypeId == HKAdaptiveLighting.DEVICE_TYPE:
            self.adaptive.device_stop(device)
            return
        if device.deviceTypeId == "hksvRecorder":
            self._hksv_device_stop(device)
            return
        if device.deviceTypeId == "hkButtons":
            return
        if device.deviceTypeId == "hkSensor":
            self._mirror_stop(device)
            return
        try:
            self.logger.debug(f"{device.name}: Stopping {device.deviceTypeId} Device {device.id}")
            device.updateStateOnServer(key="Status", value="Off")
            device.updateStateImageOnServer(indigo.kStateImageSel.PowerOff)
            # Only one devices === Bridge
            # Need to sort out unique numbering do so at start regardless as no setup needed.
            # Don't run bridge at start?  Actually will have to even if no devices.
            # Probably reasonable.
            # DONE Need QR Code for each Bridge/Device
            checkid = device.pluginProps.get("bridgeUniqueID", "")
            try:
                checkid = int(checkid)  ## stored as text by the hidden textfield, internal lists use int
            except (ValueError, TypeError):
                checkid = ""

            if checkid != "":
                self.logger.debug("Stopping {} HomeKitLink Bridge with Unique Bridge ID {}".format(device.name, checkid))
                if checkid in self.deviceBridgeNumber:
                    self.logger.debug("Checkid {} and total deviceBridgeNumber {}".format(checkid, self.deviceBridgeNumber))
                    self.deviceBridgeNumber.remove(int(checkid))
                    self.logger.debug("After: Checkid {} and total deviceBridgeNumber {}".format(checkid, self.deviceBridgeNumber))
                bridgetobedeleted = None  # = False
                drivertobedeleted = None
                threadtobedeleted = None
                for bridge in self.bridge_multiple:
                    if bridge != None:
                        # self.logger.error(f"Found a Bridge Bridge Id: {bridge.indigodeviceid}")
                        if str(bridge.indigodeviceid) == str(checkid):
                            bridge.stop()
                            bridgetobedeleted = bridge

                if bridgetobedeleted != None:

                    self.bridge_multiple.remove(bridgetobedeleted)
                    self.logger.debug("Removed Bridge {}".format(bridgetobedeleted))

                # I#t appears Accessory Driver handles the below.. which is probably why error dones't exist occasionally
                # Doesnt remove from list
                for driver in self.driver_multiple:
                    if driver != None:
                        if driver.indigodeviceid == str(checkid):
                            drivertobedeleted = driver
                            self.logger.debug(f"Found Driver to stop Driver Id: {driver.indigodeviceid}")
                            try:
                                driver.stop()
                            except RuntimeError:
                                self.logger.debug("Expected when restarting as Daemon threads already closed")
                                pass

                if drivertobedeleted != None:
                    self.portsinUse.discard(drivertobedeleted.state.port)
                    self.logger.debug(f"Driver to be deleted using port {drivertobedeleted.state.port} and portsinUse now {self.portsinUse}")
                    self.driver_multiple.remove(drivertobedeleted)
                    self.logger.debug("Removed Driver {}".format(drivertobedeleted))

                for threads in self.driverthread_multiple:
                    if threads.name == str(checkid):
                        self.logger.debug(f"Found Thread ID to also Stop..{threads.name}")
                        threadtobedeleted = threads
                        threads.join(timeout=5)
                        if threads.is_alive():
                            self.logger.debug("{} Thread is still alive. Timeout occurred. Killing.".format(threads.name))
                            self.logger.error("Should restart Plugin ideally as thread not behaving.")
                if threadtobedeleted != None:
                    self.driverthread_multiple.remove(threadtobedeleted)
                    self.logger.debug("Removed Thread object {}".format(threadtobedeleted))

                self.logger.info("{} has completed full Bridge, Driver and Bridge Thread Shutdown.".format(device.name))

                ##########################################################################

                self.logger.debug(f"Now updating internal lists of active devices, for BridgeID {checkid}")
                try:
                    ## Every entry of this bridge: its devices, and the doorbells linked to its cameras (whose own
                    ## bridge may be another one, so they can't be found from the devices' bridge setting)
                    removed = [item for item in self.device_list_internal if int(item.get("bridgeID", 99)) == checkid]
                    for item in removed:
                        self.logger.debug("Removing item:{}".format(item))
                    self.device_list_internal = [item for item in self.device_list_internal if int(item.get("bridgeID", 99)) != checkid]
                    self._sync_internal_ids()
                    for item in removed:
                        if item["deviceid"] in self.running_deviceids and item["deviceid"] not in self.device_list_internal_idonly:
                            self.running_deviceids.remove(item["deviceid"])
                except:
                    self.logger.exception("Issue updating internal lists...")

        except:
            self.logger.debug("Exception in DeviceStopCom \n", exc_info=True)

    def validateDeviceConfigUi(self, values_dict, type_id, dev_id):
        self.logger.debug("ValidateDevice Config UI called {}".format(values_dict))
        if type_id == HKAdaptiveLighting.DEVICE_TYPE:
            return self.adaptive.validate(values_dict, dev_id)
        if type_id == "hksvRecorder":
            return self._hksv_validate(values_dict, dev_id)
        if type_id == "hkButtons":
            return self._buttons_validate(values_dict, dev_id)
        if type_id == "hkSensor":
            return self._mirror_validate(values_dict, dev_id)
        if type_id == "homeKitBridgeDevice":
            ## Return in the Search box presses the dialog's default button (Save). If the search text hasn't
            ## been applied with Find, apply it and keep the dialog open instead of closing it - but only ONCE
            ## per search text: the refusal is remembered here (not only in the dialog), so pressing Save again
            ## always saves, whatever the dialog does with values returned from a refused Save.
            search = str(values_dict.get("listSearch", "") or "").strip()
            applied = str(values_dict.get("listSearchApplied", "") or "").strip()
            if search != applied and self._search_refused.get(dev_id) != search:
                self._search_refused[dev_id] = search
                values_dict["listSearchApplied"] = search   ## the list is rebuilt with it; the device selection is kept
                errors = indigo.Dict()
                errors["listSearch"] = "Search applied - choose from Device to Publish. (Return saves and closes this window; use Find. Press Save again to save.)"
                return (False, values_dict, errors)
            self._search_refused.pop(dev_id, None)
        return (True, values_dict)

    ########################################
    ########################################
    # Relay / Dimmer Action callback
    ######################
    def actionControlDevice(self, action, dev):
        ###### TURN ON ######
        if action.deviceAction == indigo.kDeviceAction.TurnOn:
            # Command hardware module (dev) to turn ON here:
            send_success = True  # Set to False if it failed.

            if send_success:
                # If success then log that the command was successfully sent.
                self.logger.info(f"sent \"{dev.name}\" on")

                # And then tell the Indigo Server to update the state.
                dev.updateStateOnServer("onOffState", True)
            else:
                # Else log failure but do NOT update state on Indigo Server.
                self.logger.error(f"send \"{dev.name}\" on failed")

        ###### TURN OFF ######
        elif action.deviceAction == indigo.kDeviceAction.TurnOff:
            # Command hardware module (dev) to turn OFF here:
            self.logger.debug(f"{dev.name} has PluginProps {dev.pluginProps}")
            # checkid = dev.pluginProps.get("bridgeUniqueID", "")

            dev.updateStateOnServer("onOffState", False)

        #######################################################################
        ###### TOGGLE ######
        elif action.deviceAction == indigo.kDeviceAction.Toggle:
            # Command hardware module (dev) to toggle here:
            # ** IMPLEMENT ME **
            new_on_state = not dev.onState
            send_success = True  # Set to False if it failed.

            if send_success:
                # If success then log that the command was successfully sent.
                self.logger.info(f"sent \"{dev.name}\" toggle")

                # And then tell the Indigo Server to update the state:
                dev.updateStateOnServer("onOffState", new_on_state)
            else:
                # Else log failure but do NOT update state on Indigo Server.
                self.logger.error(f"send \"{dev.name}\" toggle failed")

    def runConcurrentThread(self):
        # Periodically check to see that the subscription hasn't expired and that the reflector is still working.
        try:
            self.sleep(1)
            # move below to individual deviceStart as part of now major refactoring to multiple bridges.
            # self.startBridge()
            if len(self.listofenabledcameras) > 0:
                self.logger.debug("Camera Accessory Found, starting single thread to manage images.")
                self.start_CameraSnapshots()

            self.sleep(5)
            self.pluginStartingUp = False
            self.logger.info('A total of {} devices are currently selected to be published to HomeKit'.format(self.count))
            self.logger.info("{} Home Kit Accessories are now Started.".format(self.runningAccessoryCount))

            if int(self.count) > int(self.runningAccessoryCount):
                self.logger.info('Given this difference, please review devices by Menu Item, Show Device Publications & Identify Devices Running for more information.')
                self.logger.info("See Troubleshooting Menu items 1,2 and 3 from Plugin Menu for further aid")

            self.sleep(10)

            while True:
                self.sleep(5)

        except self.StopThread:
            ## stop the homekit drivers
            for driver in self.driver_multiple:
                if driver != None:
                    driver.stop()
            for bridge in self.bridge_multiple:
                if bridge != None:
                    bridge.stop()
            for threads in self.driverthread_multiple:
                threads.join(timeout=5)
                if threads.is_alive():
                    self.logger.debug("{} Thread is still alive. Timeout occurred. Killing.".format(threads.name))
                    self.logger.info("Restarting Plugin as thread not behaving.")
                    self.restartPlugin()
            self.logger.info("Completing full Bridge Shutdown ...")

        except:
            self.logger.debug("Exception in runConcurrentThread", exc_info=True)
            ## stop the homekit driver
            for driver in self.driver_multiple:
                if driver != None:
                    driver.stop()
            for bridge in self.bridge_multiple:
                if bridge != None:
                    bridge.stop()
            for threads in self.driverthread_multiple:
                threads.join(timeout=5)
                if threads.is_alive():
                    self.logger.debug("{} Thread is still alive. Timeout occurred. Killing.".format(threads.name))
                    self.logger.info("Restarting Plugin as thread not behaving.")
                    self.restartPlugin()
            self.logger.info("Completing full Bridge Shutdown ...")

            self.logger.info("Completing full Bridge(s) Shutdown...")
            self.sleep(2)
            ## update all devices and start Bridge again.
            self.driver_multiple = []
            self.bridge_multiple = []
            self.driverthread_multiple = []
            self.update_deviceList()

    def create_deviceList_internal(self):
        self.logger.debug("create Device List Internal called")
        #  ? Can't delete list as everydevice startup
        # self.device_list_internal = []
        # self.device_list_internal_idonly = []

        for item in self.device_list:
            try:
                # self.logger.debug("{}".format(item))
                ## just a list of item numbers all goodies stored in deviceProps
                device = self.return_deviceorAG(item)  # indigo.devices[item]
                if device == None:
                    self.logger.error("Error with this device ID {}.  Skipping.".format(item))
                    continue
                device_props = dict(device.pluginProps)
                devicename = device_props.get("homekit-name", "")
                deviceType = device_props.get("HomeKit_deviceSubtype", "")
                deviceSensor = device_props.get("HomeKit_deviceSensor","")
                # Move to subtype reflecting plugins belief as to type of Accessory
                # Currently Lightbulb can reflect Lightbulb_switch, HueLightBulb and now ColorTempLightBulb
                # May be others eg. Fan -- I should look at.  Again this subtype reflects the HK Accessory plugin creates
                # Change Subtype to reflect this and then do not check again.
                if str(deviceType) == "LightBulb":
                    supportsRGB = False  ## Defaulting to lamp model
                    supportsWhiteTemperature = False
                    if hasattr(device, "supportsRGB"):
                        supportsRGB = device.supportsRGB
                    if hasattr(device,"supportsWhiteTemperature"):
                        supportsWhiteTemperature = device.supportsWhiteTemperature
                    if supportsRGB and supportsWhiteTemperature:
                        deviceType = "ColorTempLightBulb"  ## Modify the internal list subtype
                    elif supportsRGB and not supportsWhiteTemperature:
                        deviceType = "HueLightBulb"
                    elif supportsWhiteTemperature:
                        deviceType = "WhiteTempLightBulb"   ## tunable white, no colour: brightness and colour temperature (as HA)
                    elif "brightnessLevel" in device.states and "brightness" in dir(device):
                        deviceType = "LightBulb"   ## Dimmer variety
                    elif type(device) == indigo.DimmerDevice:
                        deviceType = "LightBulb"  ## Dimmer variety
                    else:
                        ## simple switch
                        deviceType = "LightBulb_switch"
                    if self.debug1:
                        self.logger.debug("LightBulb Device Found and assessed.  Accessory will be a {} type of LightBulb".format(deviceType))
                if str(deviceType) == "Fan":
                    if type(device) == indigo.SpeedControlDevice:
                        deviceType = "Fan"
                    elif "brightnessLevel" in device.states:
                        deviceType = "Fan"
                    else:
                        deviceType = "Fan_switch"
                devicesensor = device_props.get("HomeKit_deviceSensor", "")
                try:
                    deviceBridgeID = int(device_props.get("HomeKit_bridgeUniqueID", 99)  )
                except ValueError:
                    deviceBridgeID = 99
                if type(device) == indigo.ActionGroup:
                    devicemodel = "Action Group"
                    manufacturerName = "Indigo Domotics"
                else:
                    if device.protocol == indigo.kProtocol.ZWave:
                        devicemodel = device.ownerProps.get("zwModelName", "Zwave Model")
                    else:
                        devicemodel = device.model

                    if device.pluginId == "com.perceptiveautomation.indigoplugin.devicecollection":
                        manufacturerName = "Indigo Domotics"
                    elif "manufacturerName" in device.ownerProps:
                        manufacturerName = device.ownerProps["manufacturerName"]
                    elif "manufactureName" in device.ownerProps:
                        manufacturerName = device.ownerProps["manufactureName"]
                    else:
                        if device.protocol == indigo.kProtocol.ZWave:
                            manufacturerName = device.ownerProps.get("zwManufactureName", "Zwave")
                        # elif
                        else:
                            manufacturerName = device.pluginId  ## truncate device name...device.pluginId
                if self.debug1:
                    self.logger.debug("Device: {},  ID: {}  Model: {} Type: {}  Sensor  {}   ManufacturerName: {}".format(devicename, item, devicemodel, deviceType, devicesensor, manufacturerName))
                # self.logger.debug("DeviceBridge Found ={}, and contents of self.deviceBridgeNumber {}".format(deviceBridgeID, self.deviceBridgeNumber))

                ## santise names ## max length of all = 64
                devicename = HKutils.cleanup_name_for_homekit(devicename)
                devicemodel = HKutils.cleanup_name_for_homekit(devicemodel)
                manufacturerName = HKutils.cleanup_name_for_homekit(manufacturerName)

                if deviceBridgeID != 99 and int(deviceBridgeID) in self.deviceBridgeNumber:
                    checkexists = self._own_index(item)   ## a linked doorbell entry for this device doesn't count
                    if checkexists == None:  ## remove those devices that don't have bridge device ID, or arent started
                        ## only add item if doesn't exist
                        self.device_list_internal.append({"deviceid": int(item),
                                                          "devicename": devicename,
                                                          "accessory": None,
                                                          "aid": int(item),
                                                          "subtype": deviceType,
                                                          "bridgeID": int(deviceBridgeID),
                                                          "devicemodel": devicemodel,
                                                          "devicesensor": devicesensor,
                                                          "manufacturername": manufacturerName})
                        self.device_list_internal_idonly.append(int(item))
            except:
                self.logger.exception("Caught Exception with device_list:  Hopefully still adding other devices..")

    # if self.debug1:
    # self.logger.debug("Self Internal List: \n\n:{}".format(self.device_list_internal))

    def get_bridge_multiple(self, driver, bridge, bridgenumber):
        try:
            extend_device_list = []
            self.logger.debug(f"get_bridge_multiple called and self.device_list_internal length {len(self.device_list_internal)}")
            for item in self.device_list_internal:
                if int(item["bridgeID"]) == int(bridgenumber):
                    # self.logger.info("Matching Bridge Found setting up Accessory.")
                    # self.sleep(0.01)
                    self.logger.debug(f"Item :{item} exists for this bridge {bridge}")
                    indigodevice = self.return_deviceorAG(item["deviceid"])
                    ## A generation number (menu: New HomeKit Identity; also Durosity's development build) goes into the
                    ## AID. Keep those AIDs exactly as made, or Home would add the accessory again as a new one.
                    deviceAID = self._accessory_aid(bridgenumber, item["deviceid"], self._aid_generation(indigodevice))
                    if self.debug1:
                        self.logger.debug("Adding Accessory Name: {},  ID  {} , Type: {}".format(item['devicename'], deviceAID, item['subtype']))
                    if item['subtype'] == "LightBulb":
                        accessory = HomeKitDevices.DimmerBulb(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] in ("ColorTempLightBulb", "WhiteTempLightBulb"):
                        ## this checks inside HueLightBulb for same aspect making colortemp - slightly out of spec
                        accessory = HomeKitDevices.HueLightBulb(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "LightBulb_switch":
                        accessory = HomeKitDevices.LightBulb(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "GarageDoor":
                        accessory = HomeKitDevices.GarageDoor(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "Door":
                        accessory = HomeKitDevices.DoorDoor(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "HueLightBulb":
                        accessory = HomeKitDevices.HueLightBulb(driver, self, item["deviceid"], item['devicename'], aid=int(deviceAID))
                    elif item['subtype'] == "MotionSensor":
                        accessory = HomeKitDevices.MotionSensor(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "TemperatureSensor":
                        accessory = HomeKitDevices.TemperatureSensor(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "LightSensor":
                        accessory = HomeKitDevices.LightSensor(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "AirQualitySensor":
                        accessory = HomeKitDevices.AirQualitySensor(driver, self, item["deviceid"], item['devicename'], aid=deviceAID,
                                                                    readings=self.air_quality_readings(indigodevice))
                    elif item['subtype'] == "HumiditySensor":
                        accessory = HomeKitDevices.HumiditySensor(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "SmokeSensor":
                        accessory = HomeKitDevices.SmokeSensor(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "Switch":
                        accessory = HomeKitDevices.SwitchSimple(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] in ("Vacuum", "LawnMower"):
                        accessory = HomeKitDevices.RobotSwitch(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "Buttons":
                        accessory = HomeKitDevices.ProgrammableButtons(driver, self, item["deviceid"], item['devicename'], aid=deviceAID,
                                                                       names=self.button_names(indigodevice))
                    elif item['subtype'] == "Security":
                        accessory = HKSecuritySystem.SecuritySystem(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "Blind":
                        accessory = HomeKitDevices.WindowCovering(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "Window":
                        accessory = HomeKitDevices.Window(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "Outlet":
                        accessory = HomeKitDevices.Outlet(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "CarbonDioxideSensor":
                        accessory = HomeKitDevices.CarbonDioxideSensor(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "CarbonMonoxideSensor":
                        accessory = HomeKitDevices.CarbonMonoxideSensor(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "ContactSensor":
                        accessory = HomeKitDevices.ContactSensor(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "LeakSensor":
                        accessory = HomeKitDevices.LeakSensor(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "LightSensor":
                        accessory = HomeKitDevices.LightSensor(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "OccupancySensor":
                        accessory = HomeKitDevices.OccupancySensor(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "Lock":
                        accessory = HomeKitDevices.Lock(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "Fan":
                        accessory = HomeKitDevices.Fanv2(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "Fan_switch":
                        accessory = HomeKitDevices.FanSimple(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "HeaterCooler":
                        accessory = HKThermostat.HeaterCooler(driver, self, item["deviceid"], item['devicename'], aid=deviceAID,
                                                              values=self.heater_cooler_values(indigodevice),
                                                              limits=self.heater_cooler_limits(indigodevice))
                        main_id = self._hc_main_id(indigodevice)
                        if main_id:
                            self._hc_zones.setdefault(main_id, set()).add(indigodevice.id)
                    elif item['subtype'] == "Thermostat":
                        accessory = HKThermostat.Thermostat(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "BlueIrisCamera":
                        cameraoptions = self.get_CameraOptions(item["deviceid"])
                        if cameraoptions == None:
                            ## Error
                            self.logger.debug("Error in getting camera settings.  Skipping setup")
                            continue
                        if self.debug7:
                            self.logger.debug("Options:\n\n{}\n".format(cameraoptions))
                        accessory = HKDevicesCamera.Camera(driver, plugin=self, indigodeviceid=item["deviceid"], display_name=item['devicename'], aid=deviceAID, config=cameraoptions)
                        ## start snapshot thread.. to save
                        if "BI_imageURL" in cameraoptions:
                            self._add_enabled_camera(cameraoptions)
                        device_add_id = indigodevice.pluginProps.get("HomeKit_doorbellId", "")
                        #DoorBelldeviceAID = int(str(bridgenumber) + str(device_add_id))
                        if device_add_id != "" and str(device_add_id) != "-1":  ## Doorbell ID exists  ## internal list = deviceid = okay to use for accessory but not here..
                            # self.runningAccessoryCount = self.runningAccessoryCount +1
                            extend_device_list.append({"deviceid": int(device_add_id),
                                                       "devicename": "Special-Doorbell",
                                                       "accessory": None,  ##link to accessory
                                                       "aid": int(device_add_id),
                                                       "subtype": "Linked-DoorBell",
                                                       "linkedcamera": int(item["deviceid"]),   ## the camera this doorbell rings
                                                       "bridgeID": int(bridgenumber),
                                                       "devicemodel": "Blue Iris DoorBell",
                                                       "devicesensor": "Blue Iris DoorBell",
                                                       "manufacturername": "Blue Iris Linked"
                                                       }
                                                      )
                            self.device_list_internal_idonly.append(int(device_add_id))
                    elif item['subtype'] == "SecuritySpyCamera":
                        cameraoptions = self.get_CameraOptions(item["deviceid"])
                        if cameraoptions == None:
                            ## Error
                            self.logger.debug("Error in getting camera settings.  Skipping setup")
                            continue
                        if self.debug7:
                            self.logger.debug("Options:\n\n{}\n".format(cameraoptions))
                        accessory = HKDevicesCameraSecuritySpy.SecuritySpyCamera(driver, plugin=self, indigodeviceid=item["deviceid"], display_name=item['devicename'], aid=deviceAID, config=cameraoptions)
                        ## start snapshot thread.. to save
                        if "SS_imageURL" in cameraoptions:
                            self._add_enabled_camera(cameraoptions)
                        device_add_id = indigodevice.pluginProps.get("HomeKit_doorbellId", "")
                        # self.logger.error("{} type and {} value".format(type(device_add_id),device_add_id))
                        # DoorBelldeviceAID = int("1000" + str(bridgenumber) + str(device_add_id))
                        if device_add_id != "" and str(device_add_id) != "-1":  ## Doorbell ID exists  ## internal list = deviceid = okay to use for accessory but not here..
                            # self.runningAccessoryCount = self.runningAccessoryCount +1
                            extend_device_list.append({"deviceid": int(device_add_id),
                                                       "devicename": "Special-Doorbell",
                                                       "accessory": None,  ##link to accessory
                                                       "aid": int(device_add_id),
                                                       "subtype": "Linked-DoorBell",
                                                       "linkedcamera": int(item["deviceid"]),   ## the camera this doorbell rings
                                                       "bridgeID": int(bridgenumber),
                                                       "devicemodel": "Security Spy DoorBell",
                                                       "devicesensor": "Security Spy DoorBell",
                                                       "manufacturername": "Security Spy Linked"
                                                       }
                                                      )
                            self.device_list_internal_idonly.append(int(device_add_id))
                    elif item['subtype'] == "UniFiProtectCamera":
                        cameraoptions = self.get_CameraOptions(item["deviceid"])
                        if cameraoptions == None:
                            self.logger.debug("Error in getting camera settings.  Skipping setup")
                            continue
                        if self.debug7:
                            self.logger.debug("Options:\n\n{}\n".format(HKDevicesCameraUniFi.mask_url(cameraoptions)))
                        accessory = HKDevicesCameraUniFi.UniFiCamera(driver, plugin=self, indigodeviceid=item["deviceid"], display_name=item['devicename'], aid=deviceAID, config=cameraoptions)
                        self._add_enabled_camera(cameraoptions)
                        device_add_id = str(cameraoptions.get("DoorBell_ID", ""))
                        if device_add_id not in ("", "-1", str(item["deviceid"])):  ## linked doorbell device (a UniFi doorbell is its own)
                            extend_device_list.append({"deviceid": int(device_add_id),
                                                       "devicename": "Special-Doorbell",
                                                       "accessory": None,  ##link to accessory
                                                       "aid": int(device_add_id),
                                                       "subtype": "Linked-DoorBell",
                                                       "linkedcamera": int(item["deviceid"]),   ## the camera this doorbell rings
                                                       "bridgeID": int(bridgenumber),
                                                       "devicemodel": "UniFi Protect DoorBell",
                                                       "devicesensor": "UniFi Protect DoorBell",
                                                       "manufacturername": "UniFi Protect Linked"
                                                       }
                                                      )
                            self.device_list_internal_idonly.append(int(device_add_id))
                    elif item['subtype'] == "Valve":
                        accessory = HomeKitDevices.Valve(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "Irrigation":
                        accessory = HomeKitDevices.Irrigation(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "Showerhead":
                        accessory = HomeKitDevices.Showerhead(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "Faucet":
                        accessory = HomeKitDevices.Faucet(driver, self, item["deviceid"], item['devicename'], aid=deviceAID)
                    elif item['subtype'] == "Linked-DoorBell":
                        self.logger.debug("Skipping Linked Doorbell, setup in Camera and does not need own accessory")
                        continue
                    else:
                        self.logger.info("Skipping No Subtype this: ID {}  Name {}  DeviceAID {}".format(item["deviceid"], item['devicename'], deviceAID))
                        continue

                    if item['subtype'] in HKSV_CAMERA_SUBTYPES:
                        self._hksv_attach(accessory, item["deviceid"], cameraoptions)
                    if getattr(accessory, "control", None):
                        self._camera_controls.setdefault(accessory.control["id"], set()).add(item["deviceid"])

                    manufacturer = item['manufacturername']
                    model = item['devicemodel']
                    serial_number = str(deviceAID)
                    firmware_version = str(self.pluginVersion).replace(".","")
                    accessory.set_info_service(manufacturer=manufacturer[:MAX_MANUFACTURER_LENGTH], model=model[:MAX_MODEL_LENGTH], serial_number=serial_number[:MAX_SERIAL_LENGTH], firmware_revision=firmware_version[:MAX_VERSION_LENGTH])
                    self.logger.debug("Adding Accessory:{}".format(accessory))
                    bridge.add_accessory(accessory)

                    # self.runningAccessoryCount = self.runningAccessoryCount +1
                    bridge.set_info_service(firmware_revision=firmware_version, manufacturer="Indigo " + self.pluginIndigoVersion, model="HomeKitLink Bridge " + str(bridgenumber), serial_number=str(bridgenumber) + "1244")
            self.device_list_internal = self.device_list_internal + extend_device_list

            # self.logger.debug("Self.Device_list_internal:\n\n{}\n".format(self.device_list_internal))
            return bridge

        except:
            self.logger.exception("Error in Get Bridge")
        ##

    ###############################################################################
    # Robot vacuums and lawn mowers - shown in HomeKit as a switch
    ###############################################################################
    def _robot_running(self, dev):
        """Is the vacuum/mower running? The chosen state (and values), else its on/off state."""
        try:
            props = dev.pluginProps
            state = props.get("HomeKit_robotState", "")
            if state not in ("", "default", "-1") and state in dev.states:
                value = dev.states[state]
                wanted = [v.strip().lower() for v in str(props.get("HomeKit_robotRunning", "")).split(",") if v.strip()]
                if wanted:
                    return str(value).strip().lower() in wanted
                if isinstance(value, (bool, int, float)):
                    return bool(value)
                return str(value).strip().lower() in ("true", "on", "yes", "1", "running", "cleaning", "mowing")
            if "onOffState" in dev.states:
                return bool(dev.states["onOffState"])
        except Exception:
            self.logger.debug("robot running check failed", exc_info=True)
        return False

    def robot_is_running(self, devid):
        try:
            return self._robot_running(indigo.devices[int(devid)])
        except Exception:
            return False

    def robot_command(self, devid, start):
        """HomeKit switched a vacuum/mower: on starts it, off sends it home."""
        try:
            if int(devid) in indigo.actionGroups:   ## an action group published as a vacuum: run it to start
                if start:
                    indigo.actionGroup.execute(int(devid))
                return
            dev = indigo.devices[int(devid)]
            what = "start" if start else "stop / go home"
            ag = dev.pluginProps.get("HomeKit_robotStart" if start else "HomeKit_robotStop", "")
            if ag not in ("", None, "default", "-1"):
                try:
                    ag_name = indigo.actionGroups[int(ag)].name
                except Exception:
                    self.logger.warning("{}: HomeKit asked to {}, but its action group (id {}) no longer exists".format(dev.name, what, ag))
                    return
                self.logger.info("{}: HomeKit asked to {} - running action group '{}'".format(dev.name, what, ag_name))
                indigo.actionGroup.execute(int(ag))
            elif "onOffState" in dev.states:
                self.logger.info("{}: HomeKit asked to {} - turning it {}".format(dev.name, what, "on" if start else "off"))
                if start:
                    indigo.device.turnOn(dev.id)
                else:
                    indigo.device.turnOff(dev.id)
            else:
                self.logger.warning("{}: HomeKit asked to {}, but the device has no on/off and no action group is chosen. "
                                    "Choose its Start and Stop action groups in HomeKitLink".format(dev.name, what))
        except Exception:
            self.logger.exception("Robot command failed")

    def robot_actiongroup_list(self, filter="", valuesDict=None, typeId="", targetId=0):
        which = "Turn the device off (default)" if filter == "stop" else "Turn the device on (default)"
        items = [("default", which), ("-1", "%%separator%%")]
        items.extend(sorted(((str(ag.id), ag.name) for ag in indigo.actionGroups), key=lambda x: x[1].lower()))
        return items

    def robot_state_list(self, filter="", valuesDict=None, typeId="", targetId=0):
        items = [("default", "Its on/off state (default)"), ("-1", "%%separator%%")]
        items.extend(self.devicestate_generator(filter, valuesDict or {}) or [])
        return items

    ###############################################################################
    # Heater-Cooler - an Indigo thermostat as the Home app's air conditioner tile.
    # Power (Active) is separate from the mode (Heat / Cool / Auto). A main unit's power
    # and mode use the standard Indigo thermostat commands. A zone (published with
    # 'Zone of' its main unit, e.g. an Actron Que zone) only turns ITSELF on or off and
    # sets its own targets: it shows the main unit's mode, and never changes the main
    # unit's mode or power - a mode change on a zone tile is ignored and put back.
    ###############################################################################
    HC_MODE_TO_HK = {"HeatCool": 0, "Heat": 1, "Cool": 2}   ## Indigo hvacMode name -> TargetHeaterCoolerState

    def _hc_main_id(self, dev):
        try:
            main = int(dev.pluginProps.get("HomeKit_hcZoneOf", "") or 0)
        except (TypeError, ValueError):
            return None
        return main if main > 0 and main != dev.id else None

    def _hc_mode_name(self, dev):
        """'Off', 'Heat', 'Cool' or 'HeatCool' (programmed modes count as their plain mode)."""
        mode = str(getattr(dev, "hvacMode", ""))
        for name in ("HeatCool", "Heat", "Cool"):
            if mode.endswith(name) or mode.endswith("Program" + name):
                return name
        if "Auto" in mode:
            return "HeatCool"
        return "Off"

    def _thermo_mode(self, dev):
        """indigo.kHvacMode Off, Heat, Cool or HeatCool: programmed modes count as their plain mode."""
        return getattr(indigo.kHvacMode, self._hc_mode_name(dev))

    def _hc_temp(self, dev, value):
        """An Indigo temperature as HomeKit Celsius (converted if the device is in Fahrenheit)."""
        value = HKutils.convert_to_float(value)
        if value is None:
            return None
        if dev.pluginProps.get("HomeKit_tempSelector", False):
            value = HKutils.fahrenheit_to_celsius(value)
        return round(value, 1)

    def heater_cooler_values(self, dev):
        """HeaterCooler characteristic values for a thermostat device (None = leave as is)."""
        values = {}
        try:
            main = None
            main_id = self._hc_main_id(dev)
            if main_id:
                try:
                    main = indigo.devices[main_id]
                except Exception:
                    main = None
            own_mode = self._hc_mode_name(dev)
            unit_mode = self._hc_mode_name(main) if main is not None else own_mode
            active = own_mode != "Off" and (main is None or unit_mode != "Off")
            values["Active"] = 1 if own_mode != "Off" else 0
            values["TargetHeaterCoolerState"] = self.HC_MODE_TO_HK.get(unit_mode)   ## Off: keep showing the last mode
            source = main if main is not None else dev
            if not active:
                values["CurrentHeaterCoolerState"] = 0                      ## inactive
            elif source.states.get("hvacHeaterIsOn"):
                values["CurrentHeaterCoolerState"] = 2                      ## heating
            elif source.states.get("hvacCoolerIsOn"):
                values["CurrentHeaterCoolerState"] = 3                      ## cooling
            else:
                values["CurrentHeaterCoolerState"] = 1                      ## idle
            temps = list(getattr(dev, "temperatures", []) or [])
            values["CurrentTemperature"] = self._hc_temp(dev, temps[0] if temps else dev.states.get("temperatureInput1"))
            values["HeatingThresholdTemperature"] = self._hc_temp(dev, getattr(dev, "heatSetpoint", None))
            values["CoolingThresholdTemperature"] = self._hc_temp(dev, getattr(dev, "coolSetpoint", None))
            values["CurrentRelativeHumidity"] = HKutils.indigo_humidity(dev)
        except Exception:
            self.logger.debug("Heater-Cooler values failed", exc_info=True)
        return values

    def heater_cooler_limits(self, dev):
        """The tile's fixed settings. Target ranges stay HomeKit's own: HomeKit only reads them when the
        bridge starts, and a zone's limits move with the main unit (Actron: its setpoint plus or minus a
        few degrees), so they're applied when a target is set instead (see _hc_clamp)."""
        return {"display_units": 1 if dev.pluginProps.get("HomeKit_tempSelector", False) else 0,
                "heat": bool(getattr(dev, "supportsHeatSetpoint", True)),
                "cool": bool(getattr(dev, "supportsCoolSetpoint", True)),
                "no_auto": bool(dev.pluginProps.get("HomeKit_noAuto", False)),
                "temp_step": HKutils.temp_step(dev.pluginProps)}

    def _hc_clamp(self, dev, char, value):
        """A new target, kept within the device's current Min/Max setpoint states if it has them."""
        states = ("MinHeatSetpoint", "MaxHeatSetpoint") if char == "HeatingThresholdTemperature" else ("MinCoolSetpoint", "MaxCoolSetpoint")
        low = HKutils.convert_to_float(dev.states.get(states[0])) if states[0] in dev.states else None
        high = HKutils.convert_to_float(dev.states.get(states[1])) if states[1] in dev.states else None
        clamped = value
        if low is not None and clamped < low:
            clamped = low
        if high is not None and clamped > high:
            clamped = high
        if clamped != value:
            self.logger.info("{}: {} target {} is outside its current range ({} to {}) - set to {}".format(
                dev.name, "heat" if char == "HeatingThresholdTemperature" else "cool", value, low, high, clamped))
        return clamped

    def _thermo_setpoint(self, accessory, dev, side, value, shown):
        """A Thermostat target from HomeKit (in the device's units), kept within the device's Min/Max setpoint
        states if it has them (as the Air Conditioner does). If clamped, HomeKit shows where it landed."""
        clamped = self._hc_clamp(dev, "HeatingThresholdTemperature" if side == "heat" else "CoolingThresholdTemperature", value)
        (indigo.thermostat.setHeatSetpoint if side == "heat" else indigo.thermostat.setCoolSetpoint)(dev.id, value=clamped)
        if clamped != value:
            accessory.set_temperature(HKutils.convert_to_float(clamped), shown)

    def _hc_refresh_zones(self, main_id):
        for zone_id in list(self._hc_zones.get(main_id, ())):
            accessory = next((i["accessory"] for i in self.device_list_internal
                              if i["deviceid"] == zone_id and i["accessory"] is not None), None)
            if accessory is not None and hasattr(accessory, "update"):
                try:
                    accessory.update(self.heater_cooler_values(indigo.devices[zone_id]))
                except Exception:
                    self.logger.debug("Heater-Cooler zone refresh failed", exc_info=True)

    def heater_cooler_set(self, accessory, char_values):
        """The Home app changed a Heater-Cooler: power, mode or targets."""
        try:
            dev = indigo.devices[accessory.indigodeviceid]
            unit = dev.pluginProps.get("HomeKit_tempSelector", False)
            main_id = self._hc_main_id(dev)
            if main_id:
                ## A zone: only itself on/off and its own targets. Never the main unit.
                if "TargetHeaterCoolerState" in char_values:
                    self.logger.info("{}: a zone follows its main unit's mode - change the mode on the main unit".format(dev.name))
                    accessory.update({"TargetHeaterCoolerState": self.heater_cooler_values(dev).get("TargetHeaterCoolerState")})
                if "Active" in char_values:
                    on = bool(char_values["Active"])
                    if on and self._hc_mode_name(dev) == "Off":
                        try:
                            unit_mode = self._hc_mode_name(indigo.devices[main_id])
                        except Exception:
                            unit_mode = "Off"
                        if unit_mode == "Off":
                            ## Main unit off: the zone would stay Off in Indigo, so the tile would stay on. Put it back.
                            self.logger.info("{}: the main unit is off - turn it on before turning on a zone".format(dev.name))
                            accessory.update({"Active": 0})
                            threading.Timer(2, self._hc_refresh_zones, args=(main_id,)).start()   ## again, in case the Home app missed it
                        else:
                            self.logger.info("{}: HomeKit turned the zone on".format(dev.name))
                            indigo.thermostat.setHvacMode(dev.id, value=getattr(indigo.kHvacMode, unit_mode))
                    elif not on and self._hc_mode_name(dev) != "Off":
                        self.logger.info("{}: HomeKit turned the zone off".format(dev.name))
                        indigo.thermostat.setHvacMode(dev.id, value=indigo.kHvacMode.Off)
            elif not getattr(dev, "supportsHvacOperationMode", True) and ("Active" in char_values or "TargetHeaterCoolerState" in char_values):
                self.logger.warning("{}: its plugin doesn't let Indigo change its mode or turn it on and off".format(dev.name))
                values = self.heater_cooler_values(dev)
                accessory.update({k: values.get(k) for k in ("Active", "TargetHeaterCoolerState")})
            else:
                active = bool(char_values.get("Active", accessory.chars["Active"].value))
                target = char_values.get("TargetHeaterCoolerState", accessory.chars["TargetHeaterCoolerState"].value)
                wanted = {0: "HeatCool", 1: "Heat", 2: "Cool"}.get(target, "Cool")
                current = self._hc_mode_name(dev)
                if not active:
                    if "Active" in char_values and current != "Off":
                        self.logger.info("{}: HomeKit turned it off".format(dev.name))
                        indigo.thermostat.setHvacMode(dev.id, value=indigo.kHvacMode.Off)
                elif current != wanted and ("Active" in char_values or "TargetHeaterCoolerState" in char_values):
                    self.logger.info("{}: HomeKit set {}".format(dev.name, {"HeatCool": "auto", "Heat": "heat", "Cool": "cool"}[wanted]))
                    indigo.thermostat.setHvacMode(dev.id, value=getattr(indigo.kHvacMode, wanted))
            for char, setter in (("HeatingThresholdTemperature", indigo.thermostat.setHeatSetpoint),
                                 ("CoolingThresholdTemperature", indigo.thermostat.setCoolSetpoint)):
                if char in char_values:
                    value = float(char_values[char])
                    if unit:
                        value = round(HKutils.celsius_to_fahrenheit(value), 1)
                    clamped = self._hc_clamp(dev, char, value)
                    setter(dev.id, value=clamped)
                    if clamped != value:   ## show where it landed even if Indigo's setpoint doesn't change
                        accessory.update({char: self._hc_temp(dev, clamped)})
        except Exception:
            self.logger.exception("Heater-Cooler: couldn't apply the Home app's change")

    def heater_cooler_zone_list(self, filter="", valuesDict=None, typeId="", targetId=0):
        items = [("none", "Not a zone - a main unit or a single AC (default)"), ("-1", "%%separator%%"),
                 ("-2", "%%disabled:A zone of this main unit:%%")]
        this = str((valuesDict or {}).get("deviceId", ""))
        for dev in indigo.devices.iter("indigo.thermostat"):
            if str(dev.id) != this:
                items.append((str(dev.id), dev.name))
        return items

    ###############################################################################
    # Air quality sensors - one Home app air quality tile per published device, with
    # any of these readings taken from the device's states. HomeKit wants densities in
    # ug/m3 (gases given in ppb are converted) and an overall level 1 Excellent .. 5 Poor:
    # the worst level of the readings (thresholds as Home Assistant: US EPA AQI bands
    # for PM, ozone and AQI; WHO guidance for VOC and NO2). CO2 is shown but not graded.
    ###############################################################################
    AQ_READINGS = [   ## (publish field, HomeKit characteristic or None, label)
        ("aqPM25", "PM2.5Density", "PM2.5"),
        ("aqPM10", "PM10Density", "PM10"),
        ("aqVOC", "VOCDensity", "VOC"),
        ("aqNO2", "NitrogenDioxideDensity", "NO2"),
        ("aqO3", "OzoneDensity", "Ozone"),
        ("aqCO2", "CarbonDioxideLevel", "CO2"),
        ("aqAQI", None, "AQI"),
    ]
    AQ_PPB_TO_UGM3 = {"aqVOC": 4.5, "aqNO2": 1.88, "aqO3": 1.96}   ## at 25 C; VOC assumes a typical indoor mix
    AQ_GUESS = {"aqPM25": ("pm25", "pm2_5", "pm2.5"), "aqPM10": ("pm10",), "aqVOC": ("voc",),
                "aqNO2": ("no2",), "aqCO2": ("co2",), "aqAQI": ("aqi",)}   ## no ozone: weather plugins' "ozone" is Dobson units

    @staticmethod
    def _aq_level(field, value):
        bands = {"aqPM25": (9, 35.4, 55.4, 125.4), "aqPM10": (54, 154, 254, 354), "aqVOC": (250, 500, 1000, 3000),
                 "aqNO2": (30, 60, 80, 90), "aqO3": (54 * 1.96, 70 * 1.96, 85 * 1.96, 105 * 1.96), "aqAQI": (50, 100, 150, 200)}
        if field not in bands:
            return 0
        for level, limit in enumerate(bands[field], start=1):
            if value <= limit:
                return level
        return 5

    def _air_quality_guess(self, dev):
        """Readings guessed from state names (e.g. pm25, voc, aqi) for a device not set up yet."""
        guess = {}
        try:
            keys = [k for k in dev.states.keys() if not k.endswith(".ui")]
        except Exception:
            return guess
        skip = ("batt", "unit", "alarm", "status", "max", "min")   ## e.g. Ecowitt's pm25Batt1 is the sensor's battery
        for field, words in self.AQ_GUESS.items():
            found = [k for k in keys if any(w in k.lower().replace(" ", "") for w in words)
                     and not any(s in k.lower() for s in skip)]
            if found:   ## the live reading before averages (pm25Ch1 before pm25Ch1Avg24h), then the shortest name
                found.sort(key=lambda k: ("avg" in k.lower() or "24h" in k.lower(), len(k)))
                guess[field] = found[0]
        if not any(guess.get(f) for f in ("aqPM25", "aqPM10", "aqVOC", "aqNO2", "aqAQI")):
            return {}   ## CO2 alone isn't an air quality sensor (it has its own type)
        return guess

    def air_quality_readings(self, dev):
        """{HomeKit characteristic: value} for a device published as an Air Quality Sensor, plus 'AirQuality'."""
        props = dev.pluginProps
        ppb = props.get("HomeKit_aqGasUnit", "ugm3") == "ppb"
        readings, levels = {}, []
        for field, char, label in self.AQ_READINGS:
            state = props.get("HomeKit_" + field, "")
            if state in ("", "none", "-1"):
                continue
            value = HKutils.convert_to_float(dev.states.get(state)) if state in dev.states else None
            if char is not None:
                readings[char] = 0.0
            if value is None:
                continue
            if ppb and field in self.AQ_PPB_TO_UGM3:
                value = value * self.AQ_PPB_TO_UGM3[field]
            levels.append(self._aq_level(field, value))
            if char == "CarbonDioxideLevel":
                readings[char] = round(min(max(value, 0), 100000), 0)
            elif char is not None:
                readings[char] = round(min(max(value, 0), 1000), 1)   ## HomeKit's range is 0-1000 ug/m3
        graded = [lvl for lvl in levels if lvl]
        readings["AirQuality"] = max(graded) if graded else 0
        return readings

    def air_quality_state_list(self, filter="", valuesDict=None, typeId="", targetId=0):
        items = [("none", "Not used"), ("-1", "%%separator%%")]
        items.extend(self.devicestate_generator(filter, valuesDict or {}) or [])
        return items

    ###############################################################################
    # HomeKitLink Sensor - mirrors one state of another Indigo device as an Indigo sensor
    # device of its own, so one device (e.g. a weather gateway) can give several HomeKit
    # sensors, each with its own ID, name, room and bridge. Nothing is stored on the source
    # device; each mirror is an ordinary published sensor, so no shared update or lookup
    # code changes. Mirrors copy the source state when the source changes (deviceUpdated)
    # and when they start.
    ###############################################################################
    ## kind: (HomeKit type, detection service, numeric?, Indigo state image, unit shown in Indigo)
    MIRROR_KINDS = {
        "temperature": ("TemperatureSensor", "service_TemperatureSensor", True, "TemperatureSensor", ""),
        "humidity": ("HumiditySensor", "service_HumiditySensor", True, "HumiditySensor", " %"),
        "light": ("LightSensor", "service_LightSensor", True, "LightSensor", " lux"),
        "contact": ("ContactSensor", "service_MotionSensor", False, None, ""),
        "motion": ("MotionSensor", "service_MotionSensor", False, None, ""),
        "occupancy": ("OccupancySensor", "service_MotionSensor", False, None, ""),
        "leak": ("LeakSensor", "service_LeakSensor", False, None, ""),
        "smoke": ("SmokeSensor", "service_SmokeSensor", False, None, ""),
        "co": ("CarbonMonoxideSensor", "service_SmokeSensor", False, None, ""),
        "co2": ("CarbonDioxideSensor", "service_SmokeSensor", False, None, ""),
        "airquality": ("AirQualitySensor", "service_AirQuality", True, None, ""),   ## one reading (mirrorAqReading)
        "value": ("", "", None, None, ""),   ## the state as it is (number or on/off); its type chosen in a bridge
    }

    MIRROR_KIND_NAMES = {"temperature": "Temperature", "humidity": "Humidity", "light": "Light", "contact": "Contact",
                         "motion": "Motion", "occupancy": "Occupancy", "leak": "Leak", "smoke": "Smoke",
                         "co": "Carbon Monoxide", "co2": "Carbon Dioxide", "airquality": "Air Quality", "value": ""}

    def _own_device_name_check(self, values_dict, dev_id, suggestion):
        """A HomeKitLink device being published needs a HomeKit name from its own settings. If it's empty, fill in
        a suggestion and refuse this Save once, so the name can be checked. A second Save always goes through
        (with the suggestion if the field is still empty), whatever the dialog does with the returned values."""
        published = str(values_dict.get("publishBridge", "none") or "none") not in ("none", "-1")
        if not published or str(values_dict.get("homekitName", "") or "").strip():
            self._name_refused.discard(dev_id)
            return None
        suggested = HKutils.cleanup_name_for_homekit(suggestion.strip()) or "HomeKitLink"
        values_dict["homekitName"] = suggested
        if dev_id in self._name_refused:
            self._name_refused.discard(dev_id)
            return None
        self._name_refused.add(dev_id)
        errors = indigo.Dict()
        errors["homekitName"] = "Check the name HomeKit will use (suggested), then Save again"
        return (False, values_dict, errors)

    def _mirror_kind(self, dev):
        return self.MIRROR_KINDS.get(str(dev.pluginProps.get("sensorKind", "")), None)

    def _mirror_value(self, mirror, source):
        """The mirror's value from its source: (value, error text or None). Numbers for numeric kinds, else on/off."""
        props = mirror.pluginProps
        state = props.get("sourceState", "")
        if state not in source.states:
            return None, "'{}' has no state '{}'".format(source.name, state)
        raw = source.states[state]
        kind = self._mirror_kind(mirror)
        if kind is None:
            return None, "no sensor kind chosen"
        if kind[2] is None:   ## Copy value only: a number, else on/off
            if isinstance(raw, bool):
                return raw, None
            value = HKutils.convert_to_float(raw)
            if value is not None:
                return value, None
            text = str(raw).strip().lower()
            if text in ("true", "on", "yes", "open", "detected", "wet"):
                return True, None
            if text in ("false", "off", "no", "closed", "clear", "dry"):
                return False, None
            return None, "'{}' isn't a number or on/off ({})".format(state, raw)
        if kind[2]:
            value = HKutils.convert_to_float(raw)
            return (value, None) if value is not None else (None, "'{}' isn't a number ({})".format(state, raw))
        when = props.get("onWhen", "true")
        if when == "equals":
            return str(raw).strip().lower() == str(props.get("onValue", "")).strip().lower(), None
        truthy = raw if isinstance(raw, bool) else (raw > 0 if isinstance(raw, (int, float)) else
                                                    str(raw).strip().lower() in ("true", "on", "yes", "1", "open", "detected", "wet"))
        return (truthy if when == "true" else not truthy), None

    def _mirror_sync(self, mirror, source=None):
        """Copy the source state into the mirror device (only when it changed)."""
        try:
            if source is None:
                source = indigo.devices[int(mirror.pluginProps.get("sourceDevice", 0))]
        except Exception:
            mirror.setErrorStateOnServer("no source")
            return
        value, error = self._mirror_value(mirror, source)
        if error:
            if mirror.errorState != "error":
                self.logger.warning("{}: {}".format(mirror.name, error))
            mirror.setErrorStateOnServer("error")
            return
        kind = self._mirror_kind(mirror)
        if kind[2] or (kind[2] is None and not isinstance(value, bool)):
            if mirror.states.get("sensorValue") != value or mirror.errorState:
                unit = "°F" if mirror.pluginProps.get("HomeKit_tempSelector", False) else ("°C" if kind[0] == "TemperatureSensor" else "")
                mirror.updateStateOnServer("sensorValue", value=value, uiValue="{}{}{}".format(round(value, 1), kind[4], unit), decimalPlaces=1)
                if kind[3]:
                    mirror.updateStateImageOnServer(getattr(indigo.kStateImageSel, kind[3]))
        elif mirror.states.get("onOffState") != value or mirror.errorState:
            mirror.updateStateOnServer("onOffState", value=bool(value))
        if mirror.errorState:
            mirror.setErrorStateOnServer(None)

    def _mirror_start(self, mirror):
        mirror.stateListOrDisplayStateIdChanged()
        try:
            source_id = int(mirror.pluginProps.get("sourceDevice", 0))
        except (TypeError, ValueError):
            source_id = 0
        for ids in self._mirrors.values():
            ids.discard(mirror.id)
        if source_id:
            self._mirrors.setdefault(source_id, set()).add(mirror.id)
        self._mirror_sync(mirror)

    def _mirror_stop(self, mirror):
        for ids in self._mirrors.values():
            ids.discard(mirror.id)

    def _mirror_source_changed(self, source):
        for mirror_id in list(self._mirrors.get(source.id, ())):
            try:
                mirror = indigo.devices[mirror_id]
            except Exception:
                continue
            if mirror.enabled:
                self._mirror_sync(mirror, source)

    def _mirror_validate(self, values_dict, dev_id):
        errors = indigo.Dict()
        if str(values_dict.get("sourceDevice", "")) in ("", "-1", "0"):
            errors["sourceDevice"] = "Choose the device to mirror"
        if str(values_dict.get("sourceState", "")) in ("", "-1"):
            errors["sourceState"] = "Choose the state to mirror"
        kind = self.MIRROR_KINDS.get(str(values_dict.get("sensorKind", "")))
        if kind is None:
            errors["sensorKind"] = "Choose what kind of sensor it is"
        if len(errors):
            return (False, values_dict, errors)
        try:
            suggestion = "{} {}".format(indigo.devices[int(values_dict.get("sourceDevice", 0))].name, self.MIRROR_KIND_NAMES.get(values_dict.get("sensorKind"), ""))
        except Exception:
            suggestion = "HomeKitLink Sensor"
        refused = self._own_device_name_check(values_dict, dev_id, suggestion)
        if refused:
            return refused
        values_dict["SupportsSensorValue"] = kind[2] is not False   ## an Indigo sensor with a value, or an on/off sensor
        values_dict["SupportsOnState"] = not kind[2]   ## Copy value only: both
        values_dict["SupportsStatusRequest"] = False
        values_dict["HomeKit_deviceSensor"] = "sensorValue"   ## numeric: its value; on/off: falls through to its on/off
        if kind[0] == "TemperatureSensor":
            values_dict["HomeKit_tempSelector"] = bool(values_dict.get("mirrorFahrenheit", False))
        else:
            values_dict["mirrorFahrenheit"] = False
        if kind[0] == "AirQualitySensor":   ## the Air Quality Sensor's own settings: this one reading, from the value
            reading = str(values_dict.get("mirrorAqReading", "aqPM25") or "aqPM25")
            for field, _char, _label in self.AQ_READINGS:
                values_dict["HomeKit_" + field] = "sensorValue" if field == reading else "none"
            values_dict["HomeKit_aqGasUnit"] = str(values_dict.get("mirrorAqUnit", "ugm3") or "ugm3")
            values_dict["HomeKit_aqConfigured"] = True
        try:
            old = indigo.devices[dev_id].pluginProps
            changed = old.get("sensorKind", "") != values_dict.get("sensorKind", "")
        except Exception:
            old, changed = {}, False
        subtype = kind[0]
        if not subtype:   ## Copy value only: the type chosen in a bridge's settings
            subtype = old.get("HomeKit_deviceSubtype", "") if old.get("HomeKit_publishDevice", False) else ""
            if not subtype and str(values_dict.get("publishBridge", "none") or "none") not in ("none", "-1"):
                errors["publishBridge"] = "Copy value only: publish it from a bridge's settings (Show All) to choose its HomeKit type"
                return (False, values_dict, errors)
        return self._own_device_publish(values_dict, dev_id, subtype, "HomeKitLink Sensor",
                                        "to update the sensor type of '{}'" if changed else None)

    def mirror_source_list(self, filter="", valuesDict=None, typeId="", targetId=0):
        """Devices a HomeKitLink Sensor can mirror: any device except HomeKitLink's own."""
        items = [(str(d.id), d.name) for d in indigo.devices if d.pluginId != self.pluginId]
        return sorted(items, key=lambda x: self._natural_key(x[1]))

    def mirror_state_list(self, filter="", valuesDict=None, typeId="", targetId=0):
        try:
            source = indigo.devices[int((valuesDict or {}).get("sourceDevice", 0))]
        except Exception:
            return [("-1", "%%disabled:Choose the device first%%")]
        items = [(key, "{}  ({})".format(key, value)) for key, value in source.states.items() if not key.endswith(".ui")]
        return sorted(items, key=lambda x: self._natural_key(x[0]))

    def mirror_source_changed(self, valuesDict, typeId="", devId=0):
        return valuesDict

    ###############################################################################
    # HomeKit Buttons - Indigo -> Home. A "hkButtons" device is published (like any
    # device) as stateless programmable switches. It does nothing in Indigo: the
    # "Press a HomeKit Button" action sends a single/double/long press to HomeKit, and
    # the Home app runs whatever the user set for that press. (The other direction,
    # Home -> Indigo, is an action group published as a switch.) Only these devices
    # are offered the "Buttons" type: a physical remote is brought in by adding the
    # action to its Indigo triggers, not by publishing the remote itself.
    ###############################################################################
    BUTTON_PRESSES = {0: "single press", 1: "double press", 2: "long press"}

    def button_names(self, dev):
        """Names for a Buttons device's buttons, from its settings."""
        try:
            count = max(1, min(10, int(dev.pluginProps.get("buttonCount", 1))))
        except (TypeError, ValueError):
            count = 1
        given = [n.strip() for n in str(dev.pluginProps.get("buttonNames", "")).split(",")]
        names = []
        for i in range(count):
            name = given[i] if i < len(given) and given[i] else "Button {}".format(i + 1)
            names.append(HKutils.cleanup_name_for_homekit(name))
        return names

    def _buttons_validate(self, values_dict, dev_id):
        errors = indigo.Dict()
        names = [n.strip() for n in str(values_dict.get("buttonNames", "")).split(",") if n.strip()]
        try:
            count = int(values_dict.get("buttonCount", 1))
        except (TypeError, ValueError):
            count = 1
        if len(names) > count:
            errors["buttonNames"] = "{} names for {} button{}".format(len(names), count, "" if count == 1 else "s")
        if len(errors):
            return (False, values_dict, errors)
        refused = self._own_device_name_check(values_dict, dev_id, "HomeKit Buttons")
        if refused:
            return refused
        try:
            old_props = indigo.devices[dev_id].pluginProps
        except Exception:
            old_props = {}
        changed = (str(old_props.get("buttonCount", "1")) != str(values_dict.get("buttonCount", "1")) or
                   str(old_props.get("buttonNames", "")) != str(values_dict.get("buttonNames", "")))
        return self._own_device_publish(values_dict, dev_id, "Buttons", "HomeKit Buttons",
                                        "to update the buttons of '{}'" if changed else None)

    def _own_device_publish(self, values_dict, dev_id, subtype, default_name, changed_reason=None):
        """'Publish to bridge' in a HomeKitLink device's own settings (Buttons, Sensor). Writes the same props as a
        bridge's own settings, so either place can publish, move or unpublish it. Restarts the bridge(s) concerned.
        changed_reason: when set, the device changed in a way HomeKit must re-read (restarts its bridge)."""
        try:
            dev = indigo.devices[dev_id]
            old_props = dev.pluginProps
        except Exception:
            dev, old_props = None, {}
        old_uid = str(old_props.get("HomeKit_bridgeUniqueID", "")) if old_props.get("HomeKit_publishDevice", False) else ""
        new_uid = str(values_dict.get("publishBridge", "none") or "none")
        new_uid = "" if new_uid in ("none", "-1") else new_uid
        homekit_name = HKutils.cleanup_name_for_homekit(str(values_dict.get("homekitName", "") or "").strip())
        name = homekit_name or (dev.name if dev is not None else default_name)
        if new_uid:
            values_dict["HomeKit_publishDevice"] = True
            values_dict["HomeKit_bridgeUniqueID"] = new_uid
            values_dict["HomeKit_deviceSubtype"] = subtype
            if dev is not None and not old_uid:
                self._publish_identity(dev, values_dict)
            ## The HomeKit name from this dialog: a new device is still "new device N" here (Indigo applies the
            ## name typed in its main dialog afterwards), and HomeKit keeps the name an accessory is added with.
            if homekit_name and values_dict.get("homekit-name") != homekit_name:
                values_dict["homekit-name"] = homekit_name
                if old_uid == new_uid and old_uid:
                    changed_reason = changed_reason or "to rename '{}' (the Home app keeps names it already has)"
            if dev is not None:
                self.device_list.add(dev.id)
        else:
            for key in [k for k in values_dict.keys() if self._unpublish_removes(k)]:   ## unpublished: none left (but its AID generation)
                del values_dict[key]
            if old_uid:
                self._unpublish_identity(values_dict)
            if dev is not None and old_uid:
                self.device_list.discard(dev.id)
                self.device_list_internal = [i for i in self.device_list_internal
                                             if i["deviceid"] != dev.id or i["subtype"] == self.LINKED_DOORBELL]
                self._sync_internal_ids()
        old_subtype = old_props.get("HomeKit_deviceSubtype", "")
        if old_uid != new_uid:
            if old_uid:
                self._restart_bridge(*self._bridge_for_uid(old_uid), "to remove '{}'".format(name))
            if new_uid:
                bridge_dev, driver = self._bridge_for_uid(new_uid)
                if not self._restart_bridge(bridge_dev, driver, "to add '{}'".format(name)):
                    self.logger.info("'{}' will be added to HomeKit when bridge '{}' starts".format(
                        name, bridge_dev.name if bridge_dev is not None else new_uid))
        elif new_uid and (changed_reason or old_subtype != subtype):
            self._restart_bridge(*self._bridge_for_uid(new_uid), (changed_reason or "to update '{}'").format(name))
        return (True, values_dict)

    def own_bridge_list(self, filter="", valuesDict=None, typeId="", targetId=0):
        """'Publish to bridge' menu of a HomeKitLink device. A bridge it's published to that no longer exists
        stays listed (and selected), so saving its settings never unpublishes it by accident."""
        items = [("none", "Not published"), ("-1", "%%separator%%")]
        known = set()
        for dev in indigo.devices.iter("self.homeKitBridgeDevice"):
            uid = str(dev.pluginProps.get("bridgeUniqueID", ""))
            if uid:
                known.add(uid)
                items.append((uid, dev.name if dev.enabled else "{} (disabled)".format(dev.name)))
        current = str((valuesDict or {}).get("publishBridge", "") or "")
        if current not in ("", "none", "-1") and current not in known:
            items.append((current, "Bridge ID {} (deleted - move it, or choose a bridge)".format(current)))
        return items

    def button_number_list(self, filter="", valuesDict=None, typeId="", targetId=0):
        try:
            names = self.button_names(indigo.devices[int(targetId)])
        except Exception:
            names = ["Button 1"]
        return [(str(i), "{} - {}".format(i, name)) for i, name in enumerate(names, start=1)]

    def action_pressHomeKitButton(self, action, dev=None, callerWaitingForResult=None):
        try:
            dev = indigo.devices[action.deviceId]
            button = int(action.props.get("button", 1) or 1)
            press = int(action.props.get("pressType", 0) or 0)
        except Exception:
            self.logger.exception("Press a HomeKit Button: bad action settings")
            return
        names = self.button_names(dev)
        label = names[button - 1] if 1 <= button <= len(names) else "button {}".format(button)
        accessory = next((item["accessory"] for item in self.device_list_internal
                          if item["deviceid"] == dev.id and item["accessory"] is not None), None)
        if accessory is None or not hasattr(accessory, "press"):
            self.logger.warning("{}: '{}' not sent - publish this Buttons device to a running HomeKitLink bridge".format(dev.name, label))
            return
        if not accessory.press(button, press):
            self.logger.warning("{}: has no button {} in HomeKit - restart its bridge after changing the buttons".format(dev.name, button))
            return
        self.logger.info("{}: '{}' {} sent to HomeKit".format(dev.name, label, self.BUTTON_PRESSES.get(press, "press")))
        dev.updateStatesOnServer([
            {"key": "lastButton", "value": button},
            {"key": "lastButtonName", "value": label},
            {"key": "lastPress", "value": self.BUTTON_PRESSES.get(press, "press")},
            {"key": "lastPressTime", "value": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
        ])

    ###############################################################################
    # HomeKit Secure Video - "HKSV Recorder" devices (phase 1)
    # Nothing here runs unless an HKSV Recorder device exists: the camera accessory
    # only gets the recording services when a Recorder points at it.
    ###############################################################################
    def adaptive_light_list(self, filter="", valuesDict=None, typeId="", targetId=0):
        """Adaptive Lighting device: its lights (HKAdaptiveLighting.py)."""
        return self.adaptive.light_list(targetId, valuesDict)

    def adaptive_action_light_list(self, filter="", valuesDict=None, typeId="", targetId=0):
        """Pause / Resume actions: All lights, or one of the Adaptive Lighting device's."""
        return self.adaptive.action_lights(targetId)

    def action_adaptivePause(self, action, dev=None, callerWaitingForResult=None):
        self.adaptive.pause(action.deviceId, action.props.get("light", "all"))

    def action_adaptiveResume(self, action, dev=None, callerWaitingForResult=None):
        self.adaptive.resume(action.deviceId, action.props.get("light", "all"))

    def adaptive_offset_light_list(self, filter="", valuesDict=None, typeId="", targetId=0):
        """Adaptive Lighting Light Offsets menu: the chosen device's lights with their offsets."""
        return self.adaptive.offset_lights((valuesDict or {}).get("adaptiveDevice", 0), for_reset=True)

    def adaptive_action_offset_list(self, filter="", valuesDict=None, typeId="", targetId=0):
        """Set Light Offset action: the Adaptive Lighting device's lights."""
        return self.adaptive.offset_lights(targetId)

    def menu_adaptiveSetOffset(self, valuesDict, typeId=""):
        if valuesDict.get("offsetLight") == "all":
            self.logger.warning("Adaptive Lighting offset: choose one light to set its offset")
            return valuesDict
        self.adaptive.set_light_offset(valuesDict.get("adaptiveDevice", 0), valuesDict.get("offsetLight", ""), valuesDict.get("offsetK", "0"))
        return valuesDict

    def menu_adaptiveResetOffsets(self, valuesDict, typeId=""):
        self.adaptive.set_light_offset(valuesDict.get("adaptiveDevice", 0), valuesDict.get("offsetLight", ""), 0)
        return valuesDict

    def action_adaptiveSetOffset(self, action, dev=None, callerWaitingForResult=None):
        self.adaptive.set_light_offset(action.deviceId, action.props.get("light", ""), action.props.get("offset", "0"))

    def adaptive_list_refresh(self, valuesDict, *args, **kwargs):
        """Show lights not in HomeKit ticked or unticked: the light list reloads."""
        return valuesDict

    def _hksv_recorder_for(self, camera_id):
        """The HKSV Recorder device for a camera (enabled or not), or None."""
        for dev in indigo.devices.iter("self.hksvRecorder"):
            if str(dev.pluginProps.get("cameraDeviceId", "")) == str(camera_id):
                return dev
        return None

    def _hksv_state_path(self, camera_id):
        return os.path.join(self.pluginprefDirectory, "hksv", "{}.json".format(int(camera_id)))

    def _hksv_attach(self, accessory, camera_id, cameraoptions):
        recorder = self._hksv_recorder_for(camera_id)
        if recorder is None:
            return
        try:
            import HKSV
            HKSV.set_debug(self.debugHKSV)
            rec_id = recorder.id
            hk = HKSV.HKSVRecording(accessory, cameraoptions or {}, self._hksv_state_path(camera_id),
                                    recorder_id=rec_id, enabled=recorder.enabled,
                                    on_state=lambda states, rid=rec_id: self._hksv_update_states(rid, states),
                                    options=self._hksv_options(recorder))
            self.hksv_by_camera[int(camera_id)] = hk
        except Exception:
            self.logger.exception("[{}] Couldn't add HomeKit Secure Video to this camera".format(accessory.display_name))

    def _hksv_options(self, recorder):
        props = recorder.pluginProps
        return {"allow_copy": bool(props.get("hksvAllowCopy", True)),
                "encoder": "libx264" if props.get("hksvEncoder", "") == "libx264" else "h264_videotoolbox",
                "doorbell_extends": bool(props.get("hksvDoorbellExtends", True))}

    def _hksv_update_states(self, recorder_id, states):
        """Push HKSV state to the Recorder device (only what changed)."""
        last = self._hksv_last_states.setdefault(recorder_id, {})
        changed = [{"key": k, "value": v} for k, v in states.items() if last.get(k) != v]
        if not changed:
            return
        try:
            dev = indigo.devices[recorder_id]
            dev.updateStatesOnServer(changed)
            last.update(states)
        except Exception:
            self.logger.debug("HKSV: couldn't update Recorder device {}".format(recorder_id), exc_info=True)

    def _hksv_set_status(self, device, status):
        self._hksv_update_states(device.id, {"status": status})

    def _hksv_camera_bridge(self, camera_id):
        """(camera device, bridge Indigo device, running driver) for a published camera."""
        try:
            camera = indigo.devices[int(camera_id)]
        except Exception:
            return None, None, None
        bridge_dev, driver = self._bridge_for_uid(camera.pluginProps.get("HomeKit_bridgeUniqueID", 99))
        return camera, bridge_dev, driver

    def _bridge_for_uid(self, uid):
        """(bridge Indigo device, running driver) for a bridge's unique id; either may be None."""
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            return None, None
        bridge_dev = None
        for dev in indigo.devices.iter("self.homeKitBridgeDevice"):
            try:
                if int(dev.pluginProps.get("bridgeUniqueID", 0)) == uid:
                    bridge_dev = dev
                    break
            except (TypeError, ValueError):
                continue
        driver = next((d for d in self.driver_multiple if d is not None and str(d.indigodeviceid) == str(uid)), None)
        return bridge_dev, driver

    def _hksv_restart_bridge(self, camera_id, why):
        camera, bridge_dev, driver = self._hksv_camera_bridge(camera_id)
        return self._restart_bridge(bridge_dev, driver, why)

    def _restart_bridge(self, bridge_dev, driver, why):
        """Disable and re-enable a running bridge (in a thread) so it re-reads its accessories."""
        if bridge_dev is None or not bridge_dev.enabled or driver is None:
            return False
        self.logger.info("Restarting bridge '{}' {}".format(bridge_dev.name, why))
        if bridge_dev.id in self._hksv_restarting:
            return True   ## already restarting (e.g. a Recorder moved between two cameras on one bridge)
        self._hksv_restarting.add(bridge_dev.id)

        def restart(dev_id=bridge_dev.id):
            try:
                t.sleep(2)   ## let a just-saved device's settings reach the server first
                indigo.device.enable(dev_id, value=False)
                t.sleep(4)
                indigo.device.enable(dev_id, value=True)
            except Exception:
                self.logger.exception("Bridge restart failed")
            finally:
                self._hksv_restarting.discard(dev_id)
        threading.Thread(target=restart, daemon=True, name="HKLS-hksv-restart").start()
        return True

    def _hksv_device_start(self, device):
        device.stateListOrDisplayStateIdChanged()
        camera_id = device.pluginProps.get("cameraDeviceId", "")
        if camera_id in ("", None):
            self._hksv_set_status(device, "No camera selected")
            return
        camera_id = int(camera_id)
        # A camera this Recorder used to point at keeps its HKSV services until its bridge restarts
        for old_id, hk in list(self.hksv_by_camera.items()):
            if hk.recorder_id == device.id and old_id != camera_id:
                self.hksv_by_camera.pop(old_id, None)
                self._hksv_restart_bridge(old_id, "to remove HomeKit Secure Video from its previous camera")
        hk = self.hksv_by_camera.get(camera_id)
        if hk is not None and hk.recorder_id == device.id and not hk.stopped:
            hk.set_options(self._hksv_options(device))
            hk.set_enabled(True)
            return
        camera, bridge_dev, driver = self._hksv_camera_bridge(camera_id)
        if camera is None:
            self._hksv_set_status(device, "Camera not found")
        elif camera.pluginProps.get("HomeKit_deviceSubtype", "") not in HKSV_CAMERA_SUBTYPES or not camera.pluginProps.get("HomeKit_publishDevice", False):
            self._hksv_set_status(device, "Camera isn't published to HomeKit")
            self.logger.warning("HKSV Recorder '{}': its camera '{}' isn't published to HomeKit, so nothing is recorded. "
                                "Publish the camera again, or delete the Recorder if the camera is no longer wanted.".format(device.name, camera.name))
        elif bridge_dev is None or not bridge_dev.enabled:
            self._hksv_set_status(device, "Camera's bridge is off")
        elif self.pluginStartingUp or driver is None:
            self._hksv_set_status(device, "Waiting for bridge")
        elif self._hksv_restart_bridge(camera_id, "to add HomeKit Secure Video to '{}'".format(camera.name)):
            self._hksv_set_status(device, "Adding to camera")

    def _hksv_device_stop(self, device):
        for hk in self.hksv_by_camera.values():
            if hk.recorder_id == device.id:
                hk.set_enabled(False)
                return
        self._hksv_set_status(device, "Disabled")

    def _hksv_device_deleted(self, device):
        self._hksv_last_states.pop(device.id, None)
        camera_id = device.pluginProps.get("cameraDeviceId", "")
        if camera_id in ("", None):
            return
        camera_id = int(camera_id)
        try:
            os.remove(self._hksv_state_path(camera_id))
        except OSError:
            pass
        hk = self.hksv_by_camera.get(camera_id)
        if hk is not None and hk.recorder_id == device.id:
            self.hksv_by_camera.pop(camera_id, None)
            self._hksv_restart_bridge(camera_id, "to remove HomeKit Secure Video from its camera")

    def _hksv_validate(self, values_dict, dev_id):
        errors = indigo.Dict()
        camera_id = values_dict.get("cameraDeviceId", "")
        if camera_id in ("", None):
            errors["cameraDeviceId"] = "Choose the camera to record"
        else:
            for dev in indigo.devices.iter("self.hksvRecorder"):
                if dev.id != dev_id and str(dev.pluginProps.get("cameraDeviceId", "")) == str(camera_id):
                    errors["cameraDeviceId"] = "'{}' already records this camera".format(dev.name)
                    break
        if len(errors):
            return (False, values_dict, errors)
        return (True, values_dict)

    def hksv_camera_list(self, filter="", valuesDict=None, typeId="", targetId=0):
        """Published HomeKitLink cameras, for the HKSV Recorder's camera menu."""
        cameras = []
        for dev_id in list(self.device_list):
            try:
                dev = indigo.devices[dev_id]
            except Exception:
                continue
            if dev.pluginProps.get("HomeKit_deviceSubtype", "") in HKSV_CAMERA_SUBTYPES:
                cameras.append((str(dev.id), dev.name))
        return sorted(cameras, key=lambda c: c[1].lower()) or [("", "No HomeKitLink cameras published")]

    ###############################################################################
    # Thread to get Cameras
    # Plugin Thread if Cameras enabled only to download from BI and save snapshots
    # Continues via Que as requested by HomeKit.  Does Not run if no cameras enabled.  Does Not Run if no HomeKit screen open
    # Does not hang HomeKit - I note some HomeKit implementations based on Python-HAP library suggest new bridges for each cameras t
    # to overcome hanging...  this fixes that and is better approach in my mind.
    # For the first time with Homekit very happy to enable Cameras because unless app open no impact,  and if open one minimal active thread only for all
    #####################################################################################
    def start_CameraSnapshots(self):
        # self.cameraSnapShots = threading.Thread(target=self.thread_cameraSnapShots, daemon=True)
        # add check for already running, in case of runconcurrent restarting

        # try:
        #     raise TypeError("Testing here")
        # except TypeError as e:
        #     raise Exception("I'm not in a good shape") from e

        if self.cameraSnapShots.is_alive() == False:
            self.logger.info("Camera Thread is being spooled up to manage camera images")
            self.cameraSnapShots.start()

    def thread_cameraSnapShots(self):
        ## with cameras open constantly pulling images and with my example of 21 enabled cameras getting now peeak CPU of about 9-10%
        ## all the time with app open open.  Essentially seems to be downloading images every 10 seconds, across 21 cameras
        ## could drop this back to each camera but still same CPU...
        ## 3 clients open and remains 15 in que... never gets to zero...
        ## need to slow down, time and refresh only when needed.
        ## will need dict of cameras with timestamp and update if >30 seconds or so

        self.logger.debug("Thread for managing all camera snapshots created and started")
        # self.logger.debug("List of enabled Camers = {}".format(self.listofenabledcameras))
        try:
            image_index = 0
            jpg_files = sorted(glob(os.path.join(self.pluginPath + "/cameras", '*.jpg')))
            total_images = len(jpg_files)
            for camera in self.listofenabledcameras:
                if "BI_name" in camera:
                    CameraName = camera["BI_name"]
                elif "SS_name" in camera:
                    CameraName = camera["SS_name"]
                elif "UP_name" in camera:
                    CameraName = camera["UP_name"]
                else:
                    CameraName = ""
                path = self.cameraimagePath + "/" + CameraName + ".jpg"
                if total_images > 0:
                    # Ensure the index is within the bounds of available images
                    image_index %= len(jpg_files)
                    # Get the image path at the current index
                    snapshot_path = jpg_files[image_index]
                    # Increment the index for the next iteration
                    image_index = (image_index + 1) % total_images
                else:
                    snapshot_path= "/System/Library/CoreServices/DefaultBackground.jpg"
                if self.debug7:
                    self.logger.debug(f"{CameraName} ---------Using Snapshot Image {snapshot_path}")
                shutil.copy(snapshot_path, path)
                if self.debug7:
                    self.logger.debug("Startup Refresh Snapshots images to Default for Camera: {}".format(path))

            # Probe all camera streams in their own background thread (debug-level output).
            # It takes ~15s+ per camera, and run here it held up every snapshot fetch, so the
            # Home app only got the default images until it finished.
            threading.Thread(target=self._probe_cameras_background, daemon=True, name="HKLS-ffprobe").start()
            session = requests.Session()
            cameracheck = {}
            while True:
                try:
                    self.sleep(0.05)  ## this made huge difference to CPU... would think would block below..
                    # self.listofenabledcameras
                    (cameraRequested, image_width) = self.camera_snapShot_Requested_que.get(block=True, timeout=int(self.camera_passive_time * 60))  ## blocks here
                    ## use tuple for que
                    if self.debug7:
                        self.logger.debug("Got request Image for this camera {} & currently {} items in que".format(cameraRequested, self.camera_snapShot_Requested_que.qsize()))
## Download as requested.
                    for camera in self.listofenabledcameras:
                        if "BI_name" in camera:
                            # self.logger.info("cameraREquested:{}  and canName:{}".format(cameraRequested, camera["BI_name"]))
                            if camera["BI_name"] == cameraRequested:
                                if self.debug7:
                                    self.logger.debug("Found matching Camera {} = {}".format(camera["BI_name"], cameraRequested))

                                # add time check for slowing down downloading.
                                # remember timing of each image for each camera
                                # currently set to 30 seconds - is plugin thread - so may make manually adjustable

                                if camera["BI_name"] in cameracheck:  # key in dict
                                    timecheck = cameracheck[cameraRequested]  # requested=BI_name here ##value
                                    if self.debug7:
                                        self.logger.debug("Found Camera name:{} in camera check with timevalue:{}".format(cameraRequested, timecheck))
                                    if t.time() - timecheck < int(self.camera_refresh_max_time) and not self._snapshot_forced(cameraRequested):  ## Plugin Config setting
                                        if self.debug7:
                                            self.logger.debug(" Skipping update as too soon, requested at timecheck difference {}".format(t.time() - timecheck))
                                        break
                                        # dont update timing
                                else:
                                    # cameracheck[cameraRequested] = t.time() ## new set the time and continue
                                    if self.debug7:
                                        self.logger.debug("Update Time for Camera {} to {}".format(cameraRequested, t.time()))

                                cameracheck[cameraRequested] = t.time()
                                camName = camera["BI_name"]
                                theURL = camera["BI_imageURL"] + "?w=" + str(image_width)
                                username = camera["BI_username"]
                                password = camera["BI_password"]
                                start = t.time()
                                path = self.cameraimagePath + '/' + camName + '.jpg'
                                if self.debug7:
                                    self.logger.debug("{}".format(path))
                                # r = r.get(theURL, auth=(str(username), str(password)), stream=True, timeout=10)
                                r = session.get(theURL, auth=(str(username), str(password)), stream=True, timeout=10)
                                # with open(path,"wb") as f:
                                #     f.write(r.content)
                                #     f.close()

                                if r.status_code == 200:
                                    with open(path, 'wb') as f:
                                        for chunk in r.iter_content(1024):
                                            f.write(chunk)
                                            if t.time() > (start + 10):
                                                self.logger.debug(u' Download Image Taking too long.  Aborted.')
                                                break
                                else:
                                    self.logger.debug("Camera Unavailable returning, Status Code:{}".format(r.status_code))
                                    self.logger.debug("Will pause downloading thread here for a few seconds")
                                    self.sleep(3)
                                self.snapshot_done[camName] = t.time()
                                if self.debug7:
                                    self.logger.debug("Downloaded Image for {}, with URL \n{}".format(camName, theURL))
                        elif "SS_name" in camera:
                            # self.logger.info("cameraREquested:{}  and canName:{}".format(cameraRequested, camera["BI_name"]))
                            if camera["SS_name"] == cameraRequested:
                                if self.debug7:
                                    self.logger.debug("Found matching Camera {} = {}".format(camera["SS_name"], cameraRequested))

                                # add time check for slowing down downloading.
                                # remember timing of each image for each camera
                                # currently set to 30 seconds - is plugin thread - so may make manually adjustable

                                if camera["SS_name"] in cameracheck:  # key in dict
                                    timecheck = cameracheck[cameraRequested]  # requested=BI_name here ##value
                                    if self.debug7:
                                        self.logger.debug("Found Camera name:{} in camera check with timevalue:{}".format(cameraRequested, timecheck))
                                    if t.time() - timecheck < 30 and not self._snapshot_forced(cameraRequested):  ## 30 seconds update
                                        if self.debug7:
                                            self.logger.debug(" Skipping update as too soon, requested at timecheck difference {}".format(t.time() - timecheck))
                                        break
                                        # dont update timing
                                else:
                                    # cameracheck[cameraRequested] = t.time() ## new set the time and continue
                                    if self.debug7:
                                        self.logger.debug("Update Time for Camera {} to {}".format(cameraRequested, t.time()))

                                cameracheck[cameraRequested] = t.time()
                                camName = camera["SS_name"]
                                start = t.time()
                                path = self.cameraimagePath + '/' + camName + '.jpg'
                                if self.debug7:
                                    self.logger.debug("{}".format(path))

                                if 'auth=' in camera["SS_imageURL"]:
                                    theURL = camera['SS_imageURL']

                                    parsed_theURL = urllib.parse.urlparse(theURL)
                                    if self.debug7:
                                        self.logger.debug(f"Parsed URL {parsed_theURL}")
                                    params_theURL = urllib.parse.parse_qs(parsed_theURL.query)
                                    if self.debug7:
                                        self.logger.debug(f"Parsed query {params_theURL}")
                                    # Update Width
                                    params_theURL['width'] = [str(image_width)]
                                    ## Remove Height - hopefully auto adjusts aspect
                                    params_theURL.pop('height', None)
                                    new_query_theURL = urllib.parse.urlencode(params_theURL, doseq=True)
                                    new_url = urllib.parse.urlunparse((parsed_theURL.scheme, parsed_theURL.netloc, parsed_theURL.path,
                                                                       parsed_theURL.params, new_query_theURL, parsed_theURL.fragment))
                                    if self.debug7:
                                        self.logger.debug(f"Using Auth for Camera Image.  {new_url}")
                                    r = session.get(new_url, stream=True, timeout=10)
                                else:
                                    theURL = camera["SS_imageURL"] + "&width=" + str(image_width)
                                    username = camera["SS_username"]
                                    password = camera["SS_password"]
                                    r = session.get(theURL, auth=(str(username), str(password)), stream=True,
                                                    timeout=10)


                                # r = r.get(theURL, auth=(str(username), str(password)), stream=True, timeout=10)
                              #  r = session.get(theURL, auth=(str(username), str(password)), stream=True, timeout=10)
                                # with open(path,"wb") as f:
                                #     f.write(r.content)
                                #     f.close()


                                if r.status_code == 200:
                                    with open(path, 'wb') as f:
                                        for chunk in r.iter_content(1024):
                                            f.write(chunk)
                                            if t.time() > (start + 10):
                                                self.logger.debug(u' Download Image Taking too long.  Aborted.')
                                                break
                                else:
                                    self.logger.debug("Error Downloading Camera Snapshot, given Status Code:{}".format(r.status_code))
                                    self.logger.debug("Quite likely camera or Security Spy offline.  Having a slight pause for effect.")
                                    self.sleep(3)
                                self.snapshot_done[camName] = t.time()
                                if self.debug7:
                                    self.logger.debug("Downloaded Image for {}, with URL \n{}".format(camName, theURL))
                        elif "UP_name" in camera:
                            if camera["UP_name"] == cameraRequested:
                                if cameraRequested in cameracheck and t.time() - cameracheck[cameraRequested] < 30 and not self._snapshot_forced(cameraRequested):  ## 30 seconds update
                                    if self.debug7:
                                        self.logger.debug("Skipping update as too soon for {}".format(cameraRequested))
                                    break
                                cameracheck[cameraRequested] = t.time()
                                path = self.cameraimagePath + '/' + cameraRequested + '.jpg'
                                fetched = HKDevicesCameraUniFi.fetch_snapshot(self, camera, path, image_width, session)
                                self.snapshot_done[cameraRequested] = t.time()
                                if not fetched:
                                    self.sleep(3)
                                elif self.debug7:
                                    self.logger.debug("Downloaded UniFi Image for {}".format(camera.get("cameraName")))
                                break
                except Empty:
                    ## Nothing downloaded for an hour update all images
                    if self.debug7:
                        self.logger.debug(f"Nothing in Camera Que for {int(self.camera_passive_time * 60)} seconds.  Updating Images...")
                    for camera in self.listofenabledcameras:
                        try:
                            if self.debug7:
                                self.logger.debug(f"Updating Images for {camera}")
                            image_width = self.camera_passive_width
                            if "BI_name" in camera:
                                # self.logger.info("cameraREquested:{}  and canName:{}".format(cameraRequested, camera["BI_name"]))
                                cameraRequested = camera["BI_name"]
                                cameracheck[cameraRequested] = t.time()
                                camName = camera["BI_name"]
                                theURL = camera["BI_imageURL"] + "?w=" + str(image_width)
                                username = camera["BI_username"]
                                password = camera["BI_password"]
                                start = t.time()
                                path = self.cameraimagePath + '/' + camName + '.jpg'
                                if self.debug7:
                                    self.logger.debug("{}".format(path))
                                r = session.get(theURL, auth=(str(username), str(password)), stream=True, timeout=10)
                                if r.status_code == 200:
                                    with open(path, 'wb') as f:
                                        for chunk in r.iter_content(1024):
                                            f.write(chunk)
                                            if t.time() > (start + 10):
                                                self.logger.debug(u' Download Image Taking too long.  Aborted.')
                                                break
                                else:
                                    self.logger.debug("Camera Unavailable returning, Status Code:{}".format(r.status_code))
                                    self.logger.debug("Will pause downloading thread here for a few seconds")
                                    self.sleep(3)
                                if self.debug7:
                                    self.logger.debug("Downloaded Image for {}, with URL \n{}".format(camName, theURL))

                            elif "SS_name" in camera:
                                cameraRequested = camera["SS_name"]
                                cameracheck[cameraRequested] = t.time()
                                camName = camera["SS_name"]
                                theURL = camera["SS_imageURL"] + "&width=" + str(image_width)
                                username = camera["SS_username"]
                                password = camera["SS_password"]
                                start = t.time()
                                path = self.cameraimagePath + '/' + camName + '.jpg'
                                if self.debug7:
                                    self.logger.debug("{}".format(path))
                                r = session.get(theURL, auth=(str(username), str(password)), stream=True, timeout=10)
                                if r.status_code == 200:
                                    with open(path, 'wb') as f:
                                        for chunk in r.iter_content(1024):
                                            f.write(chunk)
                                            if t.time() > (start + 10):
                                                self.logger.debug(u' Download Image Taking too long.  Aborted.')
                                                break
                                else:
                                    self.logger.debug("Error Downloading Camera Snapshot, given Status Code:{}".format(r.status_code))
                                    self.logger.debug("Quite likely camera or Security Spy offline.  Having a slight pause for effect.")
                                    self.sleep(3)
                                if self.debug7:
                                    self.logger.debug("Downloaded Image for {}, with URL \n{}".format(camName, theURL))
                            elif "UP_name" in camera:
                                cameracheck[camera["UP_name"]] = t.time()
                                path = self.cameraimagePath + '/' + camera["UP_name"] + '.jpg'
                                HKDevicesCameraUniFi.fetch_snapshot(self, camera, path, image_width, session)
                        except:
                            self.logger.debug("Exception Caught with one camera",exc_info=True)
                            pass
                    self.sleep(0.1)

                except:
                    self.logger.debug("exception in camera snapshots", exc_info=True)
        except self.StopThread:
            pass
        except:
            self.logger.debug("exception in camera snapShots", exc_info=True)
            pass

    ####################################################################################################################

    ## Doorbell rings. Home asks for a snapshot for the ring notification straight away, and get_snapshot normally
    ## answers with the last saved image (and queues a new one), so the notification could show the doorstep from
    ## minutes ago. A ring fetches a new image now, past the refresh limit, and get_snapshot waits for it briefly.
    RING_SNAPSHOT_WAIT = 2.0    ## seconds get_snapshot waits for the ring's image, at most
    RING_SNAPSHOT_WINDOW = 15   ## seconds after a ring that snapshot requests wait for it

    def _ring_doorbell(self, accessory):
        try:
            name = accessory.config.get(getattr(accessory, "SNAPSHOT_NAME_KEY", "BI_name"), "")
            if name:
                self.snapshot_rang[name] = t.time()
                self.snapshot_force.add(name)
                self.camera_snapShot_Requested_que.put((name, 1380))
        except Exception:
            self.logger.debug("Ring snapshot:", exc_info=True)
        accessory._char_doorbell_detected.set_value(0)
        accessory._char_doorbell_detected_switch.set_value(0)

    def _snapshot_forced(self, name):
        if name in self.snapshot_force:
            self.snapshot_force.discard(name)
            return True
        return False

    def wait_ring_snapshot(self, name):
        """Called by get_snapshot (in an executor thread): just after a ring, wait for the ring's image."""
        rang = self.snapshot_rang.get(name)
        if rang is None or t.time() - rang > self.RING_SNAPSHOT_WINDOW:
            return
        deadline = t.time() + self.RING_SNAPSHOT_WAIT
        while self.snapshot_done.get(name, 0) < rang and t.time() < deadline:
            t.sleep(0.05)
        if self.debug7:
            fresh = self.snapshot_done.get(name, 0) >= rang
            self.logger.debug(f"{name}: ring snapshot {'fresh' if fresh else 'not ready, sent the last image'}, {t.time() - rang:.2f}s after the ring")

    ####################################################################################################################

    ## Each bridge keeps its port. Ports used to be handed out in start order, so a new bridge (or any change in
    ## start order) moved every later bridge to the next port. Home apps and hubs remember a bridge's port, so they
    ## then reached the wrong bridge, failed to verify, and showed its accessories as "No Response" until they
    ## looked the bridge up again. Ports are saved in bridge_ports.json in the plugin's preferences folder.
    def _bridge_ports_file(self):
        return os.path.join(self.pluginprefDirectory, "bridge_ports.json")

    def _load_bridge_ports(self):
        """(saved ports {bridge id: port}, error). error is None when the file is fine or not there yet; otherwise
        it says why the file can't be used, and the file is then never overwritten (it may be the only record)."""
        import json
        try:
            with open(self._bridge_ports_file()) as f:
                data = json.load(f)
            ports = {str(k): int(v) for k, v in data.items()}
            bad = [k for k, v in ports.items() if not 1 <= v <= HKutils.MAX_PORT]
            if bad:
                return {}, f"port out of range for bridge {', '.join(bad)}"
            return ports, None
        except FileNotFoundError:
            return {}, None
        except Exception as error:
            return {}, str(error) or type(error).__name__

    def _bridge_port(self, uniqueID):
        """The port bridge uniqueID used before when it's free, else the next free port no other bridge has used."""
        import json
        saved, error = self._load_bridge_ports()
        uid = str(uniqueID)
        port = saved.get(uid)
        if error:
            if not getattr(self, "_bridge_ports_error_logged", False):
                self._bridge_ports_error_logged = True
                self.logger.warning(f"{os.path.basename(self._bridge_ports_file())} can't be read ({error}), so bridges get free ports without them being saved, and may move. Run Troubleshoot 4 to fix it.")
            return int(HKutils._find_next_available_port(self.startingPortNumber, self.portsinUse))
        if port is None or not self.startingPortNumber <= port <= HKutils.MAX_PORT or port in self.portsinUse or not HKutils._port_is_available(port):
            reserved = {p for k, p in saved.items() if k != uid}   ## other bridges' ports, kept for them even while they're stopped
            new_port = int(HKutils._find_next_available_port(self.startingPortNumber, self.portsinUse | reserved))
            if port is not None:
                self.logger.warning(f"Bridge {uid}: its usual port {port} isn't free, so it moves to {new_port}. Home apps may show its accessories as No Response until they find it again (restart your home hub if they don't).")
                self.__dict__.setdefault("_bridge_port_moves", {})[uid] = (port, new_port)   ## for Troubleshoot 4
            port = new_port
            saved[uid] = port
            try:
                ## write a temp file and swap it in, so a crash mid-write can't leave a half-written file
                temp = self._bridge_ports_file() + ".tmp"
                with open(temp, "w") as f:
                    json.dump(saved, f, indent=1, sort_keys=True)
                os.replace(temp, self._bridge_ports_file())
            except Exception:
                self.logger.debug("Could not save bridge ports", exc_info=True)
        return port

    def startsingleBridge(self, device, uniqueID):
        try:
            self.logger.debug(f"Attempting to start a single Bridge:  Bridge {device.name} and ID {uniqueID}")
            ## Use list syntax -1 to use the last item added to list...
            ## Should allow lists to be added/removed and restarted....
            persist_file_location = os.path.join(self.pluginprefDirectory, 'busy_home_' + str(uniqueID) + '.state')
            # add port in use check
            # currentPortNumber - has now become starting portNumber - shoudl
            nextport = self._bridge_port(uniqueID)
            self.logger.debug("Next Port available:{}".format(nextport))
           # self.zc = IndigoZeroconf(ip_version=self.select_ip_version, interfaces=self.select_interfaces, apple_p2p=self.apple_2p2)
           # self.logger.debug(f"\nmDNS Self.zc Setup: {self.select_interfaces=} {self.select_ip_version=} {self.apple_2p2=}")
           # self.async_zeroconf_instance = IndigoAsyncZeroconf(zc=self.zc)
            # Use explicit listen_address if user set HAPServeripaddress, otherwise
            # derive from ip_version selection (like HA's _DEFAULT_BIND pattern).
            effective_listen_address = self.HAPServeripaddress if self.HAPServeripaddress else self.default_listen_address
            self.logger.debug(
                f"mDNS: Starting driver for bridge {uniqueID} on port {nextport}: ip_version={self.select_ip_version} "
                f"listen={effective_listen_address} HAP address={self.HAPServeripaddress} "
                f"advertised={self.HAPAdvertised_ipaddress} interfaces={self.select_interfaces}"
            )
            #self.driver_multiple.append(HomeDriver(indigodeviceid=str(uniqueID),iid_storage=self.plugin_iidstorage, port=int(nextport), persist_file=persist_file_location, zeroconf_server=f"HomeKitLinkSiri-{uniqueID}-hap.local" , interface_choice=self.select_ip_version, zeroconf_interfaces=self.select_interfaces, address=self.HAPServeripaddress, advertised_address=self.HAPAdvertised_ipaddress))
            self.driver_multiple.append(
                HomeDriver(indigodeviceid=str(uniqueID), iid_storage=self.plugin_iidstorage, port=int(nextport),
                           persist_file=persist_file_location, zeroconf_server=f"HomeKitLinkSiri-{uniqueID}-hap.local",
                           interface_choice=self.select_ip_version, zeroconf_interfaces=self.select_interfaces,
                           listen_address=effective_listen_address, address=self.HAPServeripaddress,
                           advertised_address=self.HAPAdvertised_ipaddress))
            #self.driver_multiple.append(HomeDriver(indigodeviceid=str(uniqueID),iid_storage=self.plugin_iidstorage, port=int(nextport), persist_file=persist_file_location, zeroconf_server=f"HomeKitLinkSiri-{uniqueID}-hap.local", async_zeroconf_instance=self.async_zeroconf_instance, address=self.HAPServeripaddress, advertised_address=self.HAPAdvertised_ipaddress))
           #self.driver_multiple.append(HomeDriver(indigodeviceid=str(uniqueID), iid_storage=self.plugin_iidstorage, port=int(nextport), persist_file=persist_file_location))

            self.portsinUse.add(nextport)
            self.logger.debug("Sets of Ports Currently in Use: {}".format(self.portsinUse))
            self.bridge_multiple.append(HomeBridge(driver=self.driver_multiple[-1], plugin=self, indigodeviceid=uniqueID, display_name='HomeKitLink Bridge ' + str(uniqueID), iid_manager=HomeIIDManager(self.plugin_iidstorage, self.debug9)))
            self.driver_multiple[-1].add_accessory(accessory=self.get_bridge_multiple(self.driver_multiple[-1], self.bridge_multiple[-1], uniqueID))
            self.driverthread_multiple.append(threading.Thread(name=str(uniqueID), target=self.driver_multiple[-1].start, daemon=True))
            self.driverthread_multiple[-1].start()

            returned = self.bridge_multiple[-1].setup_message()
            self.logger.debug("Bridge {} Setup and Running.".format(uniqueID))
            updatedStates = [
                {'key': 'pincode', 'value': returned[1]},
                {'key': 'QRCode', 'value': returned[0]},
                {'key': "Status", 'value': "Operational"}
            ]
            device.updateStatesOnServer(updatedStates)
            device.updateStateImageOnServer(indigo.kStateImageSel.PowerOn)
            self.sleep(0.5)
            if len(self.listofenabledcameras) > 0:
                self.logger.debug("Camera Accessory Found, checking single thread is alive to manage images.")
                self.start_CameraSnapshots()
                ## cameras on a bridge started (or restarted) after startup: probe the ones not probed yet
                if not self.pluginStartingUp:
                    threading.Thread(target=self._probe_cameras_background, daemon=True, name="HKLS-ffprobe-new").start()
        except:
            self.logger.exception("Exception in single Bridge Startup")
            device.updateStateOnServer(key="Status", value="Error")
            device.updateStateImageOnServer(indigo.kStateImageSel.PowerOff)
            device.setErrorStateOnServer("Failure to Start Bridge.")

    # Get XML child element from dom
    # Thanks Colorado4Wheeler - https://github.com/Colorado4Wheeler/HomeKit-Bridge/blob/master/EPS%20HomeKit%20Bridge.indigoPlugin/Contents/Server%20Plugin/plugin.py
    #
    def _getChildElementsByTagName(self, elem, tagName):
        try:
            childList = []
            for child in elem.childNodes:
                if child.nodeType == child.ELEMENT_NODE and (tagName == u"*" or child.tagName == tagName):
                    childList.append(child)
            return childList
        except:
            self.logger.debug("Exception in childElement")

    #
    # Get value of element from dom
    #
    def _getElementValueByTagName(self, elem, tagName, required=True, default=None, filename=u"unknown"):
        try:
            valueElemList = self._getChildElementsByTagName(elem, tagName)
            if len(valueElemList) == 0:
                if required:
                    raise ValueError(u"required XML element <%s> is missing in file %s" % (tagName, filename))
                return default
            elif len(valueElemList) > 1:
                raise ValueError(u"found more than one XML element <%s> (should only be one) in file %s" % (tagName, filename))

            valueStr = valueElemList[0].firstChild.data
            if valueStr is None or len(valueStr) == 0:
                if required:
                    raise ValueError(u"required XML element <%s> is empty in file %s" % (tagName, filename))
                return default
            return valueStr
        except:
            self.logger.debug("Exception in ElementValuebyTagName")

    #
    def get_CameraOptions(self, indigodeviceid):
        if self.debug7:
            self.logger.debug("sorting out camera options for ID:{}".format(indigodeviceid))
        config = {}


        try:
            if indigo.devices[indigodeviceid].pluginId == "com.GlennNZ.indigoplugin.BlueIris":
                # config["support_audio"] = True
                biDev = indigo.devices[indigodeviceid]
                biWidth = biDev.states["width"]
                biHeight = biDev.states["height"]
                biName = biDev.states["optionValue"]
                biFPS = 15  # int(biDev.states["FPS"])

                supportAudio = biDev.pluginProps.get("HomeKit_audioSelector", False)

                config["support_audio"] = supportAudio
                config["BI_name"] = biDev.states["optionDisplay"]
                config["BI_camName"] = biName

                prefFile = '{}/Preferences/Plugins/com.GlennNZ.indigoplugin.BlueIris.indiPref'.format(indigo.server.getInstallFolderPath())
                biServerIp = ""
                biPort = ""
                biUser = ""
                biPass = ""

                if os.path.isfile(prefFile):
                    file = open(prefFile, 'r')
                    prefdata = file.read()
                    dom = xml.dom.minidom.parseString(prefdata)
                    prefs = self._getChildElementsByTagName(dom, u"Prefs")
                    biServerIp = self._getElementValueByTagName(prefs[0], u"serverip", required=False, default=u"")
                    biPort = self._getElementValueByTagName(prefs[0], u"serverport", required=False, default=u"")
                    biUser = self._getElementValueByTagName(prefs[0], u"serverusername", required=False, default=u"")
                    biPass = self._getElementValueByTagName(prefs[0], u"serverpassword", required=False, default=u"")

                    if biPass == "":
                        biURLrtsp = u"rtsp://{}:{}".format(biServerIp, biPort)
                        biURLhttp = u"http://{}:{}".format(biServerIp, biPort)
                    else:
                        biURLrtsp = u"rtsp://{}:{}@{}:{}".format(biUser, biPass, biServerIp, biPort)
                        biURLhttp = u"http://{}:{}@{}:{}".format(biUser, biPass, biServerIp, biPort)
                file.close()

                if biFPS <= 2: biFPS = 15

                config[HKDevicesCamera.CONF_VIDEO_CODEC] = "copy"  # "openh264" #HKDevicesCamera.DEFAULT_VIDEO_CODEC
                config[HKDevicesCamera.CONF_AUDIO_CODEC] = "libopus" #"libfdk_aac"  # "aac"
                config[HKDevicesCamera.CONF_MAX_HEIGHT] = biHeight
                config[HKDevicesCamera.CONF_MAX_WIDTH] = biWidth
                config[HKDevicesCamera.CONF_MAX_FPS] = int(biFPS)
                config[HKDevicesCamera.CONF_VIDEO_MAP] = "0:0"

                config["DoorBell_ID"] = indigo.devices[indigodeviceid].pluginProps.get("HomeKit_doorbellId", 1)  ## Always enabled doorbell
                config["BI_serverip"] = biServerIp
                config["BI_serverport"] = biPort
                config["BI_username"] = biUser
                config["BI_password"] = biPass
                config["BI_imageURL"] = "{}/image/{}".format(biURLhttp, biName)

                config["useMotionSensor"] = True
                config["start_commands_extra"] = ("-probesize 32 -analyzeduration 0 ")
                config[HKDevicesCamera.CONF_STREAM_SOURCE] = '{}/{}&stream=2&fps=15'.format(biURLrtsp, biName)

            elif indigo.devices[indigodeviceid].pluginId == "org.cynic.indigo.securityspy":
                # Get the device and it's SS server
                ssDev = indigo.devices[indigodeviceid]
                ssServerId, ssCameraNum = ssDev.ownerProps["xaddress"].split("@")
                supportAudio = ssDev.pluginProps.get("HomeKit_audioSelector", False)
                config["support_audio"] = supportAudio
                ssServer = indigo.devices[int(ssServerId)]
                ssWidth = 640
                ssHeight = 480
                ssFPS = 30
                ssUsername = "{}".format(ssServer.ownerProps["username"])
                ssPassword = "{}".format(ssServer.ownerProps["password"])
                ssuPw = u"{}:{}@".format(ssServer.ownerProps["username"], ssServer.ownerProps["password"])
                if ssServer.ownerProps["password"] == "": ssuPw = ""
                ssURL = u"http://{}{}:{}".format(ssuPw, ssServer.ownerProps["xaddress"], ssServer.ownerProps["port"])
                ssURL_rtsp = "rtsp://{}{}:{}".format(ssuPw, ssServer.ownerProps["xaddress"], ssServer.ownerProps["port"])
                if ssServer.ownerProps["xaddress"] == "":
                    ssURL = u"http://{}{}".format(ssuPw, ssServer.ownerProps["address"])
                    ssURL_rtsp = "rtsp://{}{}:{}".format(ssuPw, ssServer.ownerProps["address"], ssServer.ownerProps["port"])

                ssSystem = u"{}/++systemInfo".format(ssURL)
                try:
                    response = requests.get(ssSystem, timeout=5)  # Pull XML data
                except:
                    self.logger.debug("Exception Camera offline",exc_info=True)
                    return None

                data = response.content
                ssName = ssDev.name
                # Extract XML data
                dom = xml.dom.minidom.parseString(data)
                system = self._getChildElementsByTagName(dom, u"system")
                sscameralist = self._getChildElementsByTagName(system[0], u"cameralist")
                sscameras = self._getChildElementsByTagName(sscameralist[0], u"camera")

                # Get the width and height from XML dta
                for sscamera in sscameras:
                    try:
                        number = self._getElementValueByTagName(sscamera, u"number", required=False, default=u"")
                        if int(number) == int(ssCameraNum):
                            ssWidth = int(self._getElementValueByTagName(sscamera, u"width", required=False, default=u""))
                            ssHeight = int(self._getElementValueByTagName(sscamera, u"height", required=False, default=u""))
                            ssFPS = int(float(self._getElementValueByTagName(sscamera, u"current-fps", required=False, default=u"")))
                            ssName = str(self._getElementValueByTagName(sscamera, u"name", required=False, default=u""))
                            if ssFPS < 10: ssFPS = 10
                            break
                    except:
                        self.logger.warning(u"Unable to retrieve SecuritySpy parameters for {}, defaulting to {}x{} and {} FPS".format(ssDev.name, ssWidth, ssHeight, ssFPS))

                config[HKDevicesCamera.CONF_VIDEO_CODEC] = "libx264"  # "libx264"  # "openh264" #HKDevicesCamera.DEFAULT_VIDEO_CODEC
                config[HKDevicesCamera.CONF_AUDIO_CODEC] = "libopus" #"libfdk_aac"  # "aac"
                config[HKDevicesCamera.CONF_MAX_HEIGHT] = ssHeight
                config[HKDevicesCamera.CONF_MAX_WIDTH] = ssWidth
                config[HKDevicesCamera.CONF_MAX_FPS] = int(ssFPS)
                config[HKDevicesCamera.CONF_VIDEO_MAP] = "0:0"

                config["DoorBell_ID"] = indigo.devices[indigodeviceid].pluginProps.get("HomeKit_doorbellId", 1)
                config["SS_name"] = ssName
                config["SS_serverip"] = ssServer.ownerProps["xaddress"]
                config["SS_serverport"] = ssServer.ownerProps["port"]
                config["SS_username"] = ssUsername
                config["SS_password"] = ssPassword
                # config["SS_username_pass"] = ssuPw
                config["SS_imageURL"] = "{}/++image?cameraNum={}".format(ssURL, ssCameraNum)
                config["useMotionSensor"] = True
                config["start_commands_extra"] = ("-probesize 64 -analyzeduration 0 ")
                #      config[HKDevicesCamera.CONF_STREAM_SOURCE] = "{}/++video?cameraNum={}&width={}&height={}".format(ssURL, ssCameraNum, ssWidth, ssHeight)

                if ssWidth > 1280:
                    ssWidth = 1280
                config[HKDevicesCamera.CONF_STREAM_SOURCE] = "{}/stream?cameraNum={}&width={}".format(ssURL_rtsp, ssCameraNum, ssWidth)
            ## Support FlyingDiver new SecuritySpy Plugin.  Add Motion
            elif indigo.devices[indigodeviceid].pluginId == "com.flyingdiver.indigoplugin.securityspy":
                # Get the device and it's SS server
                ssDev = indigo.devices[indigodeviceid]
                supportAudio = ssDev.pluginProps.get("HomeKit_audioSelector", False)
                config["support_audio"] = supportAudio

                ssWidth = 640
                ssHeight = 480
                ssFPS = 30

                ssURL = ssDev.states['latest_image'] #u"http://{}{}".format(ssuPw, ssServer.ownerProps["address"])
                ssURL_rtsp = ssDev.states['live_stream'] #'"rtsp://{}{}:{}".format(ssuPw, ssServer.ownerProps["address"], ssServer.ownerProps["port"])


                ssWidth = int(ssDev.states['image_width']) #int(self._getElementValueByTagName(sscamera, u"width", required=False, default=u""))
                ssHeight = int(ssDev.states['image_height']) #int(self._getElementValueByTagName(sscamera, u"height", required=False, default=u""))
                ssFPS = round(float(ssDev.states['fps'])) #@int(float(self._getElementValueByTagName(sscamera, u"current-fps", required=False, default=u"")))
                ssName = ssDev.name
                if ssFPS < 10: ssFPS = 10

                config[HKDevicesCamera.CONF_VIDEO_CODEC] = "libx264"  # "libx264"  # "openh264" #HKDevicesCamera.DEFAULT_VIDEO_CODEC
                config[HKDevicesCamera.CONF_AUDIO_CODEC] = "libfdk_aac"  # "aac"
                config[HKDevicesCamera.CONF_MAX_HEIGHT] = ssHeight
                config[HKDevicesCamera.CONF_MAX_WIDTH] = ssWidth
                config[HKDevicesCamera.CONF_MAX_FPS] = int(ssFPS)
                config[HKDevicesCamera.CONF_VIDEO_MAP] = "0:0"

                config["DoorBell_ID"] = indigo.devices[indigodeviceid].pluginProps.get("HomeKit_doorbellId", 1)
                config["SS_name"] = ssName
                config["SS_serverip"] = "IPAddress"
                config["SS_serverport"] = "Port"
                config["SS_username"] = "Username:UsingAuth"
                config["SS_password"] = "Password:UsingAuth"
                # config["SS_username_pass"] = ssuPw
                config["SS_imageURL"] = ssURL
                config["useMotionSensor"] = True
                config["start_commands_extra"] = ("-probesize 64 -analyzeduration 0 ")
                #      config[HKDevicesCamera.CONF_STREAM_SOURCE] = "{}/++video?cameraNum={}&width={}&height={}".format(ssURL, ssCameraNum, ssWidth, ssHeight)

                if ssWidth > 1280:
                    ssWidth = 1280
                config[HKDevicesCamera.CONF_STREAM_SOURCE] = "{}&width={}".format(ssURL_rtsp,  ssWidth)

            elif HKDevicesCameraUniFi.is_unifi_camera(indigo.devices[indigodeviceid]):
                config = HKDevicesCameraUniFi.get_camera_options(self, indigo.devices[indigodeviceid])
                if config is None:
                    return None
            else:  # Yikes not a camera
                self.logger.warning("This device ID {} with Name {} ** CANNOT ** be a camera device in HomeKit. Please remove and update. ".format(indigodeviceid, indigo.devices[indigodeviceid].name))
                return None
            HKDevicesCameraUniFi.apply_talk_through(self, indigo.devices[indigodeviceid], config)   ## any camera: talk through a UniFi camera's speaker
            # Create Default Image for Accessory at beginning to avoid filenotfound exception (caught)
            # later on.
            try:
                CameraName = ""
                if "BI_name" in config:
                    CameraName = config["BI_name"]
                elif "SS_name" in config:
                    CameraName = config["SS_name"]
                elif "UP_name" in config:
                    CameraName = config["UP_name"]
                if CameraName != "":
                    path = self.cameraimagePath + "/" + CameraName + ".jpg"
                    # path = self.pluginPath + '/cameras/' + CameraName + '.jpg'
                    snapshot_path = self.pluginPath + "/cameras/snapshot.jpg"
                    shutil.copy(snapshot_path, path)
                    if self.debug7:
                        self.logger.debug("Startup Refresh Snapshots images to Default for Camera: {}".format(path))
            except:
                self.logger.debug("Caught Exception in defaulting Camera Snapshot at creation")

            self.logger.debug("Config Now\n{}\n".format(HKDevicesCameraUniFi.mask_url(config) if "UP_name" in config else config))
            return config

        except:
            self.logger.info("Error adding this Camera Accessory with Indigo ID {}".format(indigodeviceid))
            self.logger.info("Accessory has been disabled currently.  Is BlueIris or Security Spy up and running?")
            self.logger.debug("Caught Exception get Camera Options: Return Error", exc_info=True)
            return None  ## move to Camera Init

    def update_deviceList(self):
        self.count = 0
        listid = []
        for dev in indigo.devices:
            if dev.pluginProps.get("HomeKit_publishDevice", False):
                try:
                    self.count += 1
                    if (dev.id in listid) == False:
                        listid.append(dev.id)
                        self.device_list.add(dev.id)
                        # self.logger.debug(u"... '{}' published".format(dev.name))
                    else:
                        self.logger.error("Duplicate ID Skipped")
                except:
                    self.logger.exception("Startup Publish.")
        for dev in indigo.actionGroups:
            if dev.pluginProps.get("HomeKit_publishDevice", False):
                try:
                    self.count += 1
                    if (dev.id in listid) == False:
                        listid.append(dev.id)
                        self.device_list.add(dev.id)
                        # self.logger.debug(u"... Action Group: '{}' published".format(dev.name))
                    else:
                        self.logger.error("Duplicate ID Skipped")
                except:
                    self.logger.exception("Startup Publish.")

    def _check_cameraDir(self):
        if not os.path.exists(self.pluginprefDirectory):
            os.makedirs(self.pluginprefDirectory)
        camerapath = os.path.join(self.pluginprefDirectory, "cameras")
        if not os.path.exists(camerapath):
            os.makedirs(camerapath)
####
    # Code Block to automate mutliple adapter selections
    #
    def _ip_address_is_external(self, ip_addr: IPv4Address | IPv6Address) -> bool:
        return (
                not ip_addr.is_multicast
                and not ip_addr.is_loopback
                and not ip_addr.is_link_local
        )

    def _get_adapters(self):
        self.logger.debug(f"_get_adapters to generate IP address")
        list_adapters = []
        for adapter in ifaddr.get_adapters():
            if self._ip_address_is_external(adapter):
                list_adapters.append(adapter)
###

    MACOS_NAMES = {"10.13": "High Sierra", "10.14": "Mojave", "10.15": "Catalina", "11": "Big Sur", "12": "Monterey",
                   "13": "Ventura", "14": "Sonoma", "15": "Sequoia", "26": "Tahoe"}

    @classmethod
    def _macos_name(cls, ver):
        """'15.7.2' -> 'Sequoia' (10.x by major.minor, later by major), '' when not known."""
        parts = str(ver).split(".")
        return cls.MACOS_NAMES.get(".".join(parts[:2]) if parts[0] == "10" else parts[0], "")

    @staticmethod
    def _wrap_path(path, width=95):
        """A long path split before a '/' into lines of about width characters."""
        lines = [""]
        for piece in re.findall(r"/?[^/]+|/", str(path)):
            if lines[-1] and len(lines[-1]) + len(piece) > width:
                lines.append("")
            lines[-1] += piece
        return lines

    def _startup_info(self, name, version, plugin_id):
        """(label, value) lines for the startup banner. Each part is best effort: a failure shows '?'."""
        def safe(fn):
            try:
                return fn()
            except Exception:
                return "?"
        def run(*cmd):
            return subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout.strip()
        def macos():
            ver = platform.mac_ver()[0]
            return "macOS {} {}".format(ver, self._macos_name(ver)).strip()
        def hardware():
            cpu = run("/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string") or platform.machine()
            cores = run("/usr/sbin/sysctl", "-n", "hw.ncpu")
            mem_gb = int(run("/usr/sbin/sysctl", "-n", "hw.memsize") or 0) / 1024 ** 3
            return "{}, {} cores, {:.0f} GB memory".format(cpu, cores, mem_gb)
        def bridges():
            all_bridges = list(indigo.devices.iter("self.homeKitBridgeDevice"))
            published = sum(1 for d in indigo.devices if d.pluginProps.get("HomeKit_publishDevice", False)) + \
                sum(1 for a in indigo.actionGroups if a.pluginProps.get("HomeKit_publishDevice", False))
            return "{} ({} enabled), {} devices / action groups published".format(
                len(all_bridges), sum(1 for d in all_bridges if d.enabled), published)
        def recorders():
            recs = list(indigo.devices.iter("self.hksvRecorder"))
            return "{} ({} enabled)".format(len(recs), sum(1 for d in recs if d.enabled)) if recs else "none"
        def upgraded():
            last = str(self.pluginPrefs.get("lastStartedVersion", "") or "")
            self.pluginPrefs["lastStartedVersion"] = version
            return "  🆕 upgraded from {}".format(last) if last and last != version else ""
        def addresses():
            found = []
            for adapter in ifaddr.get_adapters():
                for ip in adapter.ips:
                    if ip.is_IPv4 and not str(ip.ip).startswith(("127.", "169.254.")):
                        found.append("{} {}".format(adapter.nice_name, ip.ip))
            return ", ".join(found) or "none found"
        def libraries():
            import pyhap.const, zeroconf
            return "HAP-python {}, zeroconf {}".format(pyhap.const.__version__, zeroconf.__version__)
        def settings():
            prefs = self.pluginPrefs
            return "improved live view {}, BlueIris remote stream {}, log level {}".format(
                "on" if prefs.get("liveImproved", True) else "off", prefs.get("bi_remote_stream", "0"),
                {5: "detailed debugging", 10: "debugging", 20: "informational", 30: "warnings", 40: "errors"}.get(
                    int(prefs.get("showDebugLevel", 20) or 20), prefs.get("showDebugLevel")))
        ffmpeg = self.ffmpeg_command_line
        lines = [
            ("🧩 Plugin:", f"{name} {version}  ({plugin_id})" + safe(upgraded)),
            ("🟦 Indigo:", safe(lambda: f"{indigo.server.version}, at {indigo.server.getInstallFolderPath()}")),
            ("💻 Mac:", "{}, {} ({}), '{}'".format(safe(macos), safe(lambda: run("/usr/sbin/sysctl", "-n", "hw.model")),
                                                   safe(platform.machine), safe(socket.gethostname))),
            ("🧠 Hardware:", safe(hardware)),
            ("🐍 Python:", "{} at {}".format(sys.version.split()[0], sys.prefix)),
            ("📚 Libraries:", safe(libraries)),
            ("🎬 FFmpeg:", safe(lambda: " ".join(run(ffmpeg, "-version").split()[2:3]) or "?")
                + (" (bundled with HomeKitLink)" if "homekitlink_ffmpeg" in str(ffmpeg) else "")),
        ]
        ## no emoji on these lines: an emoji shows two characters wide, so one more space lines them up
        lines += [("", (" at " if i == 0 else "    ") + part) for i, part in enumerate(self._wrap_path(ffmpeg))]
        lines += [
            ("🌉 Bridges:", safe(bridges)),
            ("🎥 HKSV Recorders:", safe(recorders)),
            ("🌅 Adaptive Lighting:", safe(lambda: HKAdaptiveLighting.startup_summary(
                '{}/Preferences/Plugins/com.GlennNZ.indigoplugin.HomeKitLink-Siri'.format(indigo.server.getInstallFolderPath())))),
            ("🔧 Settings:", safe(settings)),
            ("🔌 IP addresses:", safe(addresses)),
        ]
        return lines

    def _set_live_tuning(self, prefs):
        """Improved live view (plugin setting, on by default): matching video ports, 1200-byte packets, and re-encoded
        video sized and tuned for the request (see HKutils.live_tuning). Off: live view exactly as before 0.8.44."""
        on = bool(prefs.get("liveImproved", True))
        self.liveTuningPorts = self.liveTuningEncode = self.liveTuningScale = on
        self.liveTuningScope = "all"
        self.liveTuningViewers = set()
        self.logger.debug(f"Live view: {'improved (matching ports, HomeKit-sized re-encoding)' if on else 'previous settings (Improved live view is off)'}.")

    def _migrate_durosity_build(self):
        """Devices set up with Durosity's development build (unifi-hksv-twoway), changed once at startup:
        - its UniFi camera type "UniFiCamera" becomes ours, "UniFiProtectCamera" (otherwise the camera isn't
          published and Home drops it). The accessory ID doesn't change, so Home keeps it as the same accessory.
        - it switched HKSV on with a camera setting (HomeKit_unifiHKSV); here HKSV needs a HomeKit Secure Video
          Recorder device for the camera: say so once, and remove the old setting.
        - it switched two-way audio on by itself for doorbells and cameras with a speaker; here it's the camera's
          Two-way audio setting: say so once."""
        for dev in indigo.devices:
            try:
                props = dev.pluginProps
                hksv_on = props.get("HomeKit_unifiHKSV", None) is not None
                old_unifi = props.get("HomeKit_deviceSubtype", "") == "UniFiCamera"
                if not (hksv_on or old_unifi):
                    continue
                if old_unifi:
                    props["HomeKit_deviceSubtype"] = "UniFiProtectCamera"
                    self.logger.info(f"{dev.name}: UniFi camera set up with Durosity's development build, now a 'UniFi Protect Camera' here.")
                    if not props.get("HomeKit_unifiTwoWay", False):
                        self.logger.info(f"{dev.name}: two-way audio (talk from the Home app) is off. If this camera or doorbell has a speaker, tick 'Two-way audio' in its HomeKit settings.")
                if hksv_on:
                    if props.get("HomeKit_unifiHKSV", False) and self._hksv_recorder_for(dev.id) is None:
                        self.logger.warning(f"{dev.name}: HomeKit Secure Video was on for this camera in Durosity's development build. Here it needs its own device: "
                                            f"create a 'HomeKit Secure Video Recorder' device (New Device → HomeKitLink Siri) and choose this camera.")
                    props.pop("HomeKit_unifiHKSV", None)
                    props.pop("HomeKit_hksvReady", None)
                dev.replacePluginPropsOnServer(props)
            except Exception:
                self.logger.debug(f"Durosity build migration failed for {getattr(dev, 'name', dev)}", exc_info=True)

    def startup(self):
        self.debugLog(u"Starting Plugin. startup() method called.")
        self.device_list = set()  ## NB this is list of devices wished to be seen in HomeKit, self_device_list_internal - is list of Devices actually published
        self.logger.info('Finding devices to publish to HomeKit Given Startup...')
        self.logger.debug("Checking Plugin Prefs Directory")

            ## Shutting down plugin

        ## Create Prefs Directory and Camera for images directory
        self._check_cameraDir()
        camerapath = os.path.join(self.pluginprefDirectory, "cameras")
        self.cameraimagePath = camerapath

        self.logger.debug("Saving Camera Snapshots to:{}".format(self.cameraimagePath))
        self._migrate_durosity_build()
        self.update_deviceList()
        indigo.devices.subscribeToChanges()
        self.create_deviceList_internal()

        self.plugin_iidstorage = AccessoryIIDStorage(self.pluginId, self.pluginprefDirectory+str("/AccessoryIIDStorage.storage"), self.debug9 )
        self.plugin_iidstorage.startup()

    def shutdown(self):
        self.logger.info("Shutting down HomeKitLink")
        HKTalkStream.stop_server()

    @staticmethod
    def _talk_port(value):
        try:
            port = int(str(value).strip())
        except (TypeError, ValueError):
            return HKTalkStream.DEFAULT_HTTP_PORT
        return port if 1024 <= port <= 65535 else HKTalkStream.DEFAULT_HTTP_PORT

    ### Subscription Changes
    ########################################
    '''
    deviceUpdate - receives update from all Indigo Devices.  Checks again list of device.id (HK published/active devices)
    If matches - check index of self.internal_device_list list to find appropriate accessory we wish to control
    Then depending on device and matches -- send back to accessory value/data based on this change
    This with plugin_getter and plugin_setter (which accessory class call) are the mainstay of 2 way information
    The plugin side is doing most of the data checking - but limiting factor would be deviceUpdated catching everything even if could async off
    '''

    ########################################
    def deviceDeleted(self, deleted_device):
        # Watch for any devices that we care about and see if we need to push a change up to HomeKit
        super(Plugin, self).deviceDeleted(deleted_device)
        if deleted_device.pluginId == self.pluginId and deleted_device.deviceTypeId == "hksvRecorder":
            self._hksv_device_deleted(deleted_device)
            return
        for mirror_id in list(self._mirrors.pop(deleted_device.id, ())):   ## its HomeKitLink Sensors lose their source
            try:
                mirror = indigo.devices[mirror_id]
                self.logger.warning("{}: the device it mirrors ('{}') was deleted".format(mirror.name, deleted_device.name))
                mirror.setErrorStateOnServer("no source")
            except Exception:
                pass

        try:
            if deleted_device.id in self.device_list_internal_idonly:
                # It's one we care about
                for item in [i for i in self.device_list_internal if i["deviceid"] == deleted_device.id]:   ## its own and any linked-doorbell entries
                    self.logger.debug("Deleting item:{}".format(item))
                self.device_list_internal = [i for i in self.device_list_internal if i["deviceid"] != deleted_device.id]
                self._sync_internal_ids()
                self.logger.warning("{} was deleted while published to HomeKit: its bridge restarts to remove it from the Home app".format(deleted_device.name))
                try:
                    bridgeID = int(deleted_device.pluginProps.get("HomeKit_bridgeUniqueID", 99))
                except ValueError:
                    bridgeID = 99
                if bridgeID != 99:
                    self.logger.info("Deleted Device appears to be running off Bridge {}.  Attempting to restart Bridge and reset all Accessories.".format(bridgeID))
                    for device in indigo.devices.iter("self"):
                        # if device.enabled:  ## enabled or disabled if exists want to save state file
                        uniqueID = device.pluginProps.get("bridgeUniqueID", 99)
                        if int(uniqueID) == int(bridgeID):
                            # matching device found
                            indigo.device.enable(device.id, False)
                            ## Turn off
                            self.sleep(1)  ##  given async exit probably needs this
                            indigo.device.enable(device.id, True)

            if deleted_device.id in self.device_list:
                ## this is list of all wished to published devices, event those off/not currently enabled for example.
                ## this list is created on startup - but delete here
                self.device_list.discard(deleted_device.id)
                self.logger.debug("Device: {}, just deleted, was published and within HomeKit, will likely need appropriate Bridge Restarted.".format(deleted_device.name))
        except:
            self.logger.debug("Caught Exception in Delete Device", exc_info=True)

    ########################################

    def deviceUpdated(self, original_device, updated_device):

        ## Below checks for device in device list and if device updated, then update its states
        #  Question is whether I send this quickly back to Accessory to 'process' in a async fashion
        #  May be quicker?  May be less customisable/selectable though, errors in Accessory harder to trace/tend to crash
        #  Plugin here still will have to receive device updates.. so very marginally checking happening
        #

        try:
            super(Plugin, self).deviceUpdated(original_device, updated_device)

            if self.pluginStartingUp:
                self.logger.debug("Still starting up. Ignoring device update")
                return
            if original_device.id in self._hc_zones:   ## a main unit changed: its Heater-Cooler zones show its mode
                self._hc_refresh_zones(original_device.id)
            if original_device.id in self._camera_controls:   ## a camera's control device changed
                self._camera_control_refresh(updated_device)
            if original_device.id in self._mirrors:   ## a mirrored device changed: its HomeKitLink Sensors copy it
                self._mirror_source_changed(updated_device)
            if original_device.id in self.adaptive.watched:   ## a light in an Adaptive Lighting device changed
                try:
                    self.adaptive.light_changed(original_device, updated_device)
                except Exception:
                    self.logger.exception("Adaptive Lighting: light change failed")
            if original_device.id not in self.device_list_internal_idonly:
                return

            ## Every entry for this device: e.g. a doorbell linked to one or more cameras AND published itself.
            ## Each is updated on its own, so a problem with one doesn't stop the others.
            for checkindex in [i for i, item in enumerate(self.device_list_internal) if item["deviceid"] == original_device.id]:
                try:
                    self._device_updated_entry(checkindex, original_device, updated_device)
                except AttributeError:
                    self.logger.info(f"HomeKitLink Published Device: {original_device.name} caused a Nonetype error, this usually means device, or entire bridge has not correctly started.")
                    self.logger.debug("Caught exception in Device Update", exc_info=True)
                except Exception:
                    self.logger.debug("Caught exception in Device Update", exc_info=True)

        except (AttributeError):
            self.logger.info(f"HomeKitLink Published Device: {original_device.name} caused a Nonetype error, this usually means device, or entire bridge has not correctly started.")
            self.logger.debug("Caught exception in Device Update", exc_info=True)
        except:
            self.logger.debug("Caught exception in Device Update", exc_info=True)
        ## Motion Detected

    def _device_updated_entry(self, checkindex, original_device, updated_device):
        """One internal-list entry of a changed device: its accessory, by its HomeKit type. A device can
        have several entries (e.g. a doorbell linked to a camera and also published itself), and each is
        updated; 'return' here only ends this entry."""
        this_is_debug_device = False
        if self.debug2:
            self.logger.debug("Device Changed that interested in...{}".format(original_device.name))
            self.logger.debug("Device Found in Device List. CheckIndex Key Exists :{}".format(checkindex))
        if self.debug2:
            self.logger.debug("Subtype:{}, and type(original_device):{} & devicesensor:{}".format(
                self.device_list_internal[checkindex]["subtype"], type(original_device),
                self.device_list_internal[checkindex]["devicesensor"]))
        ## Debug Device Update Found.
        if self.debugDeviceid == original_device.id:
            self.logger.warning("{0:=^130}".format(" Device Selected for Logging "))
            self.logger.warning(f"Original Device States:\n{original_device.states} ")
            self.logger.warning(f"Updated Device States: \n{updated_device.states} ")
            this_is_debug_device = True

        updateddevice_subtype = self.device_list_internal[checkindex]["subtype"]

        if str(updateddevice_subtype) == "Thermostat":
            if self.debug2:
                self.logger.debug("Found Thermostat Matching Device...")
            if this_is_debug_device:
                self.logger.info("Found Thermostat Matching Device...")
            if hasattr(updated_device, "temperatures"):  ## double check here in
                if original_device.temperatures != updated_device.temperatures:
                    listtemps = updated_device.temperatures
                    if isinstance(listtemps, list):
                        temptosend = sum(listtemps) / len(listtemps)  ##average of all values
                    elif isinstance(listtemps, (float, int)):
                        temptosend = listtemps
                    else:
                        temptosend = 1.3
                    if self.debug2:
                        self.logger.debug("Updating Temperature to {}".format(temptosend))
                    if this_is_debug_device:
                        self.logger.warning("Updating Temperature to {}".format(temptosend))
                    # add conversion for F disable to test TODO big
                    self.device_list_internal[checkindex]["accessory"].set_temperature(HKutils.convert_to_float(temptosend), "current")
                    # self.device_list_internal[checkindex]["accessory"].char_current_temp.set_value(HKutils.convert_to_float(temptosend))
            if getattr(updated_device, "humidities", None) != getattr(original_device, "humidities", None):
                self.device_list_internal[checkindex]["accessory"].set_humidity(HKutils.indigo_humidity(updated_device))

            if hasattr(updated_device, "hvacMode"):  ## double check here in
                base_mode = self._thermo_mode(updated_device)   ## programmed modes count as their plain mode
                if original_device.hvacMode != updated_device.hvacMode:
                    ## set target mode when hvacMode changes
                    newmode = updated_device.hvacMode
                    listHvacModes = {indigo.kHvacMode.Off: 0,
                                     indigo.kHvacMode.Heat: 1,
                                     indigo.kHvacMode.Cool: 2,
                                     indigo.kHvacMode.HeatCool: 3,
                                     indigo.kHvacMode.ProgramHeat: 1,
                                     indigo.kHvacMode.ProgramCool: 2,
                                     indigo.kHvacMode.ProgramHeatCool: 3}
                    homekitModeWished = listHvacModes.get(newmode, 0)
                    if getattr(self.device_list_internal[checkindex]["accessory"], "heat_only", False):
                        homekitModeWished = 1 if homekitModeWished else 0   ## heat-only: anything but Off shows as Heat
                    if homekitModeWished == 3 and getattr(self.device_list_internal[checkindex]["accessory"], "no_auto", False):
                        pass   ## no Auto mode in HomeKit: keep showing the last mode
                    else:
                        self.device_list_internal[checkindex]["accessory"].char_target_heat_cool.set_value(homekitModeWished)

                    ## Mode has been changed need to update target and range for HomeKit
                    if 'setpointCool' in updated_device.states:
                        setpointcool = updated_device.states['setpointCool']
                        setpointheat = updated_device.states['setpointHeat']
                        if base_mode == indigo.kHvacMode.Off:
                            pass
                        elif base_mode == indigo.kHvacMode.Heat:
                            ## set targettemp to setpointHeat
                            self.device_list_internal[checkindex]["accessory"].set_temperature(HKutils.convert_to_float(setpointheat), "target")
                        elif base_mode == indigo.kHvacMode.Cool:
                            ## set targettemp to setpointHeat
                            self.device_list_internal[checkindex]["accessory"].set_temperature(HKutils.convert_to_float(setpointcool), "target")
                        elif base_mode == indigo.kHvacMode.HeatCool:
                            ## set targettemp to setpointHeat
                            self.device_list_internal[checkindex]["accessory"].set_temperature(HKutils.convert_to_float(setpointcool), "coolthresh")
                            self.device_list_internal[checkindex]["accessory"].set_temperature(HKutils.convert_to_float(setpointheat), "heatthresh")
                    ## Given mode change also change the current setting depending on heater cooler mode immediately
                    if base_mode == indigo.kHvacMode.Off:
                        if self.debug2:
                            self.logger.debug(f"hvacMode == Off")
                        self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(0)
                    elif base_mode == indigo.kHvacMode.Heat:
                        ## set targettemp to setpointHeat
                        if self.debug2:
                            self.logger.debug(f"hvacMode == Heat and current Heater is {updated_device.states['hvacHeaterIsOn']}")
                        if 'hvacHeaterIsOn' in updated_device.states:
                            if updated_device.states["hvacHeaterIsOn"]==True:
                                self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(1)
                            else:
                                self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(0)
                    elif base_mode == indigo.kHvacMode.Cool and not getattr(self.device_list_internal[checkindex]["accessory"], "heat_only", False):
                        if self.debug2:
                            self.logger.debug(f"hvacMode == Cool and current Cooler is {updated_device.states['hvacCoolerIsOn']}")
                        if 'hvacCoolerIsOn' in updated_device.states:
                            if updated_device.states["hvacCoolerIsOn"] == True:
                                self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(2)
                            else:
                                self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(0)  #cooling
                    elif base_mode == indigo.kHvacMode.HeatCool:
                        ## set targettemp to setpointHeat
                        if self.debug2:
                            self.logger.debug(f"hvacMode == HeatCool and current Cooler is {updated_device.states['hvacCoolerIsOn']}, and Heater is {updated_device.states['hvacHeaterIsOn']}")
                        if 'hvacCoolerIsOn' in updated_device.states:
                            if updated_device.states["hvacCoolerIsOn"] == True:
                                self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(2)
                            elif updated_device.states["hvacHeaterIsOn"] == True:
                                self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(1)  #cooling
                            else:
                                self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(0)
                    if this_is_debug_device:
                        self.logger.warning("Setting Target and Current Mode of Hvac. Mode Wished. {}".format(homekitModeWished))
                    if self.debug2:
                        self.logger.debug("Thermostat Device has been changed, updating all temp targets/setpoints")

                if 'hvacHeaterIsOn' in updated_device.states and 'hvacCoolerIsOn' in updated_device.states:
                    if updated_device.states["hvacHeaterIsOn"] != original_device.states["hvacHeaterIsOn"] or updated_device.states["hvacCoolerIsOn"] != original_device.states["hvacCoolerIsOn"] :
                        ## current allowed 0,1,2 only
                        ## target allowed
                        if self.debug2:
                            self.logger.debug("Thermostat Device Heater On or Cooler On has changed.  Updating.")
                        '''
                        Current
                             "Cool": 2,
                             "Heat": 1,
                             "Off": 0
                        Target
                            "Auto": 3,
                            "Cool": 2,
                            "Heat": 1,
                            "Off": 0
                        '''
                        # if homekitModeWished != 3:
                        #     # if not auto set to heat or cool or 0
                        #     self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(homekitModeWished)
                        #     # Crashed Home Kit with no error message
                        #     # add ability for fan idle if temp reached - well attempt to.  Seems from this and below code block doesn't occur in auto modes
                        #
                        # else:
                            # if auto - is the hvac heating or cooling currently..  Use Image selector...
                        if base_mode == indigo.kHvacMode.Off:
                            if self.debug2:
                                self.logger.debug(f"hvacMode == Off")
                            self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(0)
                        elif base_mode == indigo.kHvacMode.Heat:
                            ## set targettemp to setpointHeat
                            if self.debug2:
                                self.logger.debug(f"hvacMode == Heat and current Heater is {updated_device.states['hvacHeaterIsOn']}")
                            if updated_device.states["hvacHeaterIsOn"]==False:
                                self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(0)
                            else:
                                self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(1)
                        elif base_mode == indigo.kHvacMode.Cool:
                            if self.debug2:
                                self.logger.debug(f"hvacMode == Cool and current Cooler is {updated_device.states['hvacCoolerIsOn']}")
                            if updated_device.states["hvacCoolerIsOn"] == False:
                                self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(0)
                            else:
                                self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(2)  #cooling
                        elif base_mode == indigo.kHvacMode.HeatCool:
                            ## set targettemp to setpointHeat
                            if self.debug2:
                                self.logger.debug(f"hvacMode == HeatCool and current Cooler is {updated_device.states['hvacCoolerIsOn']}, and Heater is {updated_device.states['hvacHeaterIsOn']}")
                            if updated_device.states["hvacCoolerIsOn"] == True:
                                self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(2)
                            elif updated_device.states["hvacHeaterIsOn"] == True:
                                self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(1)  #cooling
                            else:
                                self.device_list_internal[checkindex]["accessory"].char_current_heat_cool.set_value(0)


            if "setpointCool" in updated_device.states:
                if self.debug2:
                    self.logger.debug(f"setpointCool Found: Original: {original_device.states['setpointCool']} and updated:  {updated_device.states['setpointCool']} ")
                if original_device.states["setpointCool"] != updated_device.states["setpointCool"]:
                    setpointCool = updated_device.states["setpointCool"]
                    if self.debug2:
                        self.logger.debug("Updating setpointCool to {}".format(setpointCool))
                    if this_is_debug_device:
                        self.logger.warning("Updating setpointCool to {}".format(setpointCool))
                    self.device_list_internal[checkindex]["accessory"].set_temperature(HKutils.convert_to_float(setpointCool), "setpointCool")
            if "setpointHeat" in updated_device.states:
                if original_device.states["setpointHeat"] != updated_device.states["setpointHeat"]:
                    setpointHeat = updated_device.states["setpointHeat"]
                    if self.debug2:
                        self.logger.debug("Updating setpointHeat to {}".format(setpointHeat))
                    if this_is_debug_device:
                        self.logger.warning("Updating setpointHeat to {}".format(setpointHeat))
                    self.device_list_internal[checkindex]["accessory"].set_temperature(HKutils.convert_to_float(setpointHeat), "setpointHeat")

        elif str(updateddevice_subtype) in ("TemperatureSensor", "HumiditySensor", "LightSensor"):  # , "OccupancySensor", "ContactSensor", "CarbonDioxideSensor"):  ## example of one way sesnor
            if type(original_device) == indigo.SensorDevice:
                sensortouse = self.device_list_internal[checkindex]["devicesensor"]
                if sensortouse != "sensorValue":
                    if sensortouse != "":
                        if sensortouse in updated_device.states:
                            ## add below check for this state after changed
                            if updated_device.states[sensortouse] != original_device.states[sensortouse]:
                                sensorvalue = HKutils.convert_to_float(updated_device.states[sensortouse])
                                if type(sensorvalue) in (float, int):
                                    if sensorvalue > 100000:  ## should be hit by LightSensor or really really hot days...
                                        sensorvalue = 100000
                                if self.debug2:
                                    self.logger.debug("Device {} ,SensortoUse {} SensorValue:{} + type(sensorValue) {}".format(updated_device.name, sensortouse, sensorvalue, type(sensorvalue)))
                                if this_is_debug_device:
                                    self.logger.warning("Device {} ,SensortoUse {} SensorValue:{} + type(sensorValue) {}".format(updated_device.name, sensortouse, sensorvalue, type(sensorvalue)))

                                if str(updateddevice_subtype) == "TemperatureSensor":
                                    if this_is_debug_device:
                                        self.logger.warning("Temperature Sensor found, sending to HKAccessory to convert.  Current Sensorvalue {}".format(sensorvalue))
                                    self.device_list_internal[checkindex]["accessory"].set_temperature(HKutils.convert_to_float(sensorvalue))
                                else:
                                    if this_is_debug_device:
                                        self.logger.warning("Humidity or Light Sensor found, Sending Sensorvalue {}".format(sensorvalue))
                                    self.device_list_internal[checkindex]["accessory"].char_temp.set_value(HKutils.convert_to_float(sensorvalue))
                else:
                    if "sensorValue" in updated_device.states:
                        if original_device.states["sensorValue"] != updated_device.states["sensorValue"]:
                            sensorvalue = HKutils.convert_to_float(updated_device.states["sensorValue"])
                            if type(sensorvalue) in (float, int):
                                if sensorvalue > 100000:  ## should be hit by LightSensor or really really hot days...
                                    sensorvalue = 100000
                            if self.debug2:
                                self.logger.debug("Device {} + SensorValue:{} + type(sensorValue) {}".format(
                                    updated_device.name, sensorvalue, type(sensorvalue)))
                            if this_is_debug_device:
                                self.logger.warning("Device {} + SensorValue:{} + type(sensorValue) {}".format(
                                    updated_device.name, sensorvalue, type(sensorvalue)))
                            if self.debug1:
                                self.logger.debug("Found a Sensor value, using that")
                            if str(updateddevice_subtype) == "TemperatureSensor":
                                if this_is_debug_device:
                                    self.logger.warning("Temperature Sensor found, sending to HKAccessory to convert.  Current Sensorvalue {}".format(sensorvalue))
                                self.device_list_internal[checkindex]["accessory"].set_temperature(HKutils.convert_to_float(sensorvalue))
                            else:
                                if this_is_debug_device:
                                    self.logger.warning("Humidity or Light Sensor found, Sending Sensorvalue {}".format(sensorvalue))
                                self.device_list_internal[checkindex]["accessory"].char_temp.set_value(HKutils.convert_to_float(sensorvalue))

                            #self.device_list_internal[checkindex]["accessory"].char_temp.set_value(sensorvalue)  ##CurrentTemperature is chartemp
                ## else check internal list for sensor State that we wish to return back
            else:
                sensortouse = self.device_list_internal[checkindex]["devicesensor"]
                if sensortouse != "":
                    if sensortouse in updated_device.states:
                        if updated_device.states[sensortouse] != original_device.states[sensortouse]:
                            sensorvalue = HKutils.convert_to_float(updated_device.states[sensortouse])
                            if type(sensorvalue) in (float, int):
                                if sensorvalue > 100000:  ## should be hit by LightSensor or really really hot days...
                                    sensorvalue = 100000
                            if self.debug2:
                                self.logger.debug(
                                    "Device {} ,SensortoUse {} SensorValue:{} + type(sensorValue) {}".format(
                                        updated_device.name, sensortouse, sensorvalue, type(sensorvalue)))

                            if this_is_debug_device:
                                self.logger.debug("Device {} ,SensortoUse {} SensorValue:{} + type(sensorValue) {}".format(
                                    updated_device.name, sensortouse, sensorvalue, type(sensorvalue)))
                            if str(updateddevice_subtype) == "TemperatureSensor":
                                if this_is_debug_device:
                                    self.logger.warning("Temperature Sensor found, sending to HKAccessory to convert.  Current Sensorvalue {}".format(sensorvalue))
                                self.device_list_internal[checkindex]["accessory"].set_temperature(HKutils.convert_to_float(sensorvalue))
                            else:
                                if this_is_debug_device:
                                    self.logger.warning("Humidity or Light Sensor found, Sending Sensorvalue {}".format(sensorvalue))
                                self.device_list_internal[checkindex]["accessory"].char_temp.set_value(HKutils.convert_to_float(sensorvalue))

            # sensor type updated and check Battery
            if "batteryLevel" in updated_device.states:
                battery_accessory = self.device_list_internal[checkindex]["accessory"]
                if getattr(battery_accessory, "_char_battery", None) and getattr(battery_accessory, "_char_low_battery", None):
                    if updated_device.states["batteryLevel"] != original_device.states.get("batteryLevel"):
                        batteryLevel = HKutils.convert_to_float(updated_device.states["batteryLevel"])
                        if batteryLevel is not None:
                            battery_accessory._char_battery.set_value(batteryLevel)
                            is_low_battery = 1 if batteryLevel < self.low_battery_threshold else 0
                            battery_accessory._char_low_battery.set_value(is_low_battery)
                            if self.debug2:
                                self.logger.debug( "{}: Updated battery level to {}".format(updated_device.name, batteryLevel) )


        elif str(updateddevice_subtype) in ("LeakSensor", "OccupancySensor", "SmokeSensor", "ContactSensor", "CarbonMonoxideSensor", "MotionSensor", "CarbonDioxideSensor"):  ## example of one way sesnor
            if type(original_device) == indigo.SensorDevice:
                sensortouse = self.device_list_internal[checkindex]["devicesensor"]
                if sensortouse != "sensorValue":
                    if sensortouse != "":
                        if sensortouse in updated_device.states:
                            if updated_device.states[sensortouse] != original_device.states[sensortouse]:
                                sensorvalue = updated_device.states[sensortouse]
                                if self.debug2:
                                    self.logger.debug("Device {} ,SensortoUse {} SensorValue:{} + type(sensorValue) {}".format(updated_device.name, sensortouse, sensorvalue, type(sensorvalue)))
                                if this_is_debug_device:
                                    self.logger.warning("Device {} ,SensortoUse {} SensorValue:{} + type(sensorValue) {}".format(updated_device.name, sensortouse, sensorvalue, type(sensorvalue)))
                                self.device_list_internal[checkindex]["accessory"].char_on.set_value(sensorvalue)
                else:
                    if "sensorValue" in updated_device.states:
                        if original_device.states["sensorValue"] != updated_device.states["sensorValue"]:
                            sensorvalue = updated_device.states["sensorValue"]
                            if self.debug2:
                                self.logger.debug("Device {} + sensorValue:{} + type(sensorValue) {}".format(updated_device.name, sensorvalue, type(sensorvalue)))
                            if this_is_debug_device:
                                self.logger.warning("Device {} + sensorValue:{} + type(sensorValue) {}".format(updated_device.name, sensorvalue, type(sensorvalue)))

                            self.device_list_internal[checkindex]["accessory"].char_on.set_value(sensorvalue)  ##CurrentTemperature is chartemp
                ## else check internal list for sensor State that we wish to return back
            else:
                sensortouse = self.device_list_internal[checkindex]["devicesensor"]
                if sensortouse != "":
                    if sensortouse in updated_device.states:
                        if updated_device.states[sensortouse] != original_device.states[sensortouse]:
                            sensorvalue = updated_device.states[sensortouse]
                            if self.debug2:
                                self.logger.debug("Device {} ,SensortoUse {} SensorValue:{} + type(sensorValue) {}".format(updated_device.name, sensortouse, sensorvalue, type(sensorvalue)))
                            if this_is_debug_device:
                                self.logger.warning("Device {} ,SensortoUse {} SensorValue:{} + type(sensorValue) {}".format(updated_device.name, sensortouse, sensorvalue, type(sensorvalue)))

                            self.device_list_internal[checkindex]["accessory"].char_on.set_value(sensorvalue)
            # sensor type updated and check Battery
            if "batteryLevel" in updated_device.states:
                battery_accessory = self.device_list_internal[checkindex]["accessory"]
                if getattr(battery_accessory, "_char_battery", None) and getattr(battery_accessory, "_char_low_battery", None):
                    if updated_device.states["batteryLevel"] != original_device.states.get("batteryLevel"):
                        batteryLevel = HKutils.convert_to_float(updated_device.states["batteryLevel"])
                        if batteryLevel is not None:
                            battery_accessory._char_battery.set_value(batteryLevel)
                            is_low_battery = 1 if batteryLevel < self.low_battery_threshold else 0
                            battery_accessory._char_low_battery.set_value(is_low_battery)
                            if self.debug2:
                                self.logger.debug( "{}: Updated battery level to {}".format(updated_device.name, batteryLevel) )
            # This sensor has its own state, handled above: done. Only a sensor with no state of its own (a relay
            # or plain on/off device) falls through to the onOffState step below, which is its update.
            if self.device_list_internal[checkindex]["devicesensor"] in updated_device.states:
                return

        elif str(updateddevice_subtype) == "Lock" :  ## example of one way sesnor
            # if type(original_device) == indigo.RelayDevice:
            if updated_device.states['onOffState'] != original_device.states['onOffState']:
                newstate = updated_device.states["onOffState"]
                if self.debug2:
                    self.logger.debug("NewState of Device:{} & State: {} ".format(updated_device.name, newstate))
                if this_is_debug_device:
                    self.logger.warning("NewState of Device:{} & State: {} ".format(updated_device.name, newstate))
                self.device_list_internal[checkindex]["accessory"].char_target_state.set_value(newstate)
                self.device_list_internal[checkindex]["accessory"].char_current_state.set_value(newstate)
                return
            elif "lastChangedVia" in updated_device.states and updated_device.states['lastChangedVia'] != original_device.states['lastChangedVia']:
                ## Locks send Onoffstate, and then lastchangedvia update.
                ## homekit appears to like some time between target and current
                ## below here - resend back to homekit update on this other trigger.
                newstate = updated_device.states["onOffState"]
                if self.debug2:
                    self.logger.debug("NewState of Device:{} & State: {} ".format(updated_device.name, newstate))
                if this_is_debug_device:
                    self.logger.warning("NewState of Device:{} & State: {} ".format(updated_device.name, newstate))
                self.device_list_internal[checkindex]["accessory"].char_target_state.set_value(newstate)
                self.device_list_internal[checkindex]["accessory"].char_current_state.set_value(newstate)

        elif str(updateddevice_subtype) == "Security":
            if updated_device.states != original_device.states:
                if self.debug2:
                    self.logger.debug("NewState of Device:{} & State: {} ".format(updated_device.name, updated_device.states))
                if this_is_debug_device:
                    self.logger.warning("NewState of Device:{} & State: {} ".format(updated_device.name, updated_device.states))

                if self.device_list_internal[checkindex]['manufacturername'] == "com.frightideas.indigoplugin.dscAlarm":
                    if "state" in updated_device.states:
                        if updated_device.states['state'] != original_device.states['state']:  # focusing only on changes of 'state' (not LED, Time etc)
                            self.device_list_internal[checkindex]["accessory"].set_fromdeviceUpdate(updated_device.states)
                else:
                    self.device_list_internal[checkindex]["accessory"].set_fromdeviceUpdate(updated_device.states)
                return

        elif str(updateddevice_subtype) == "GarageDoor":
            ## doorState (0-5) first, then onOffState / binaryInput1; "obstructed" when the device has it
            accessory = self.device_list_internal[checkindex]["accessory"]
            if hasattr(accessory, "update_door"):
                if self.debug2 or this_is_debug_device:
                    self.logger.debug("GarageDoor {}: {}".format(updated_device.name, accessory.door_values(updated_device, accessory.on_opens)))
                accessory.update_door(updated_device)
            return

        elif str(updateddevice_subtype) == "AirQualitySensor":
            accessory = self.device_list_internal[checkindex]["accessory"]
            accessory.update(self.air_quality_readings(updated_device))
            if "batteryLevel" in updated_device.states and getattr(accessory, "_char_battery", None):
                if updated_device.states["batteryLevel"] != original_device.states.get("batteryLevel"):
                    batteryLevel = HKutils.convert_to_float(updated_device.states["batteryLevel"])
                    if batteryLevel is not None:
                        accessory._char_battery.set_value(batteryLevel)
                        accessory._char_low_battery.set_value(1 if batteryLevel < self.low_battery_threshold else 0)
            return
        elif str(updateddevice_subtype) == "HeaterCooler":
            self.device_list_internal[checkindex]["accessory"].update(self.heater_cooler_values(updated_device))
            return
        elif str(updateddevice_subtype) in ("Vacuum", "LawnMower"):
            running = self._robot_running(updated_device)
            if running != self._robot_running(original_device):
                if self.debug2:
                    self.logger.debug(f"{updated_device.name}: {updateddevice_subtype} running is now {running}")
                self.device_list_internal[checkindex]["accessory"].char_on.set_value(running)
            return
        elif str(updateddevice_subtype) in ("Valve","Irrigation","Showerhead","Faucet"):
            # if type(original_device) == indigo.RelayDevice:
            if updated_device.states['onOffState'] != original_device.states['onOffState']:
                newstate = updated_device.states["onOffState"]
                currentstate = 1 if newstate == True else 0
                if self.debug2:
                    self.logger.debug(f"{updateddevice_subtype} Subtype NewState of Device:{updated_device.name} & State: {newstate} & new State {currentstate}")
                self.device_list_internal[checkindex]["accessory"].set_valve_state(currentstate)
                return
        # Check Doorbell prior to Camera..
        elif str(updateddevice_subtype) == "Linked-DoorBell":
            accessory = self.device_list_internal[checkindex]["accessory"]
            if HKDevicesCameraUniFi.is_unifi_camera(updated_device):   ## a UniFi doorbell's button rings this camera too
                if HKDevicesCameraUniFi.doorbell_rang(original_device, updated_device) and getattr(accessory, "_char_doorbell_detected", None) is not None:
                    self.logger.info("[{}] doorbell ring from '{}' sent to HomeKit".format(accessory.display_name, updated_device.name))
                    self._ring_doorbell(accessory)
            elif "onOffState" in updated_device.states:  ## double check Linked Doorbell are set only to have onOffStates
                if updated_device.states['onOffState'] != original_device.states['onOffState']:
                    newstate = updated_device.onState
                    if self.debug2:
                        self.logger.debug("OnOffState Changed...and New State {}".format(newstate))
                    if self.debug2:
                        self.logger.debug("OnOffState of Device:{} & State: {} ".format(updated_device.name, newstate))
                    ## Trigger doorbell if state change, rather than just On.if newstate:  ##
                    self._ring_doorbell(accessory)
            # if Doorbell nothing further to do... return regardless
            return

        elif str(updateddevice_subtype) == "BlueIrisCamera":  #update
            # if type(original_device) == indigo.RelayDevice:
            motionEnabled = updated_device.pluginProps.get("HomeKit_motionEnabled", True)
            if motionEnabled:
                if updated_device.states['Motion'] != original_device.states['Motion']:
                    newstate = updated_device.states["Motion"]
                    if self.debug2:
                        self.logger.debug("Motion Changed...and New State {}".format(newstate))
                    if self.debug2:
                        self.logger.debug("NewState of Device:{} & State: {} ".format(updated_device.name, newstate))
                    self.device_list_internal[checkindex]["accessory"].char_motion_detected.set_value(newstate)
                    return
            return   ## a camera has no on/off tile: the onOffState step below doesn't apply

        elif str(updateddevice_subtype) == "UniFiProtectCamera":
            accessory = self.device_list_internal[checkindex]["accessory"]
            if HKDevicesCameraUniFi.doorbell_rang(original_device, updated_device) and getattr(accessory, "_char_doorbell_detected", None) is not None:
                self.logger.info("[{}] UniFi doorbell ring sent to HomeKit".format(updated_device.name))
                self._ring_doorbell(accessory)
            if updated_device.pluginProps.get("HomeKit_motionEnabled", True):
                newstate = HKDevicesCameraUniFi.motion_active(updated_device)
                if newstate != HKDevicesCameraUniFi.motion_active(original_device):
                    if self.debug2:
                        self.logger.debug("UniFi Motion Changed: {} {}".format(updated_device.name, newstate))
                    accessory.char_motion_detected.set_value(newstate)
            return

        elif str(updateddevice_subtype) == "SecuritySpyCamera":
            # if type(original_device) == indigo.RelayDevice:

            motionEnabled = updated_device.pluginProps.get("HomeKit_motionEnabled", True)
            if self.debug2:
                self.logger.debug(f"Within the SecuritySpyCamera Motion Check. {motionEnabled=}")

            if motionEnabled:
                if 'event_on' in updated_device.states:  ## Other plugin doesnt have it
                    if updated_device.states['event_on'] != original_device.states['event_on']:
                        newstate = updated_device.states["event_on"]
                        if self.debug2:
                            self.logger.debug("Motion Changed...and New State {}".format(newstate))
                        if self.debug2:
                            self.logger.debug("NewState of Device:{} & State: {} ".format(updated_device.name, newstate))
                        self.device_list_internal[checkindex]["accessory"].char_motion_detected.set_value(newstate)
                        return
            return   ## a camera has no on/off tile: the onOffState step below doesn't apply

        elif str(updateddevice_subtype) == "Fan":
            ## Fan device has a brightnessLevel below, likely dimmer update Rotation speed with that.
            ## Onoff will be active at bottom as well
            if "brightnessLevel" in updated_device.states:
                if updated_device.states['brightnessLevel'] != original_device.states['brightnessLevel']:
                    brightness = updated_device.states["brightnessLevel"]
                    if self.debug2:
                        self.logger.debug("This is a Fan: But found a brightnessLevel state try using that:  ValuetoSet: {}".format(brightness))
                    if isinstance(brightness, int):
                        self.device_list_internal[checkindex]["accessory"].char_rotation_speed.set_value(brightness)
            elif type(updated_device) == indigo.SpeedControlDevice:
                ## Speed control device update speedLevel hope rest follows... hard to test
                ## strange device, hard to test
                ## update speed index to that set by Homekit 0-100 fits
                if updated_device.speedLevel != original_device.speedLevel:
                    speedLevel = updated_device.speedLevel
                    if self.debug2:
                        self.logger.debug("This is a Fan (HK) & SpeedControlDevice (indigo) found a speedLevel state try using that:  speedLevel: {}".format(speedLevel))
                    if isinstance(speedLevel, int):
                        self.device_list_internal[checkindex]["accessory"].char_rotation_speed.set_value(speedLevel)

        elif str(updateddevice_subtype) in ("Blind", "Window", "Door"):
            if "brightnessLevel" in updated_device.states:
                if updated_device.states['brightnessLevel'] != original_device.states['brightnessLevel']:
                    brightness = updated_device.states["brightnessLevel"]
                    if self.debug2:
                        self.logger.debug("Blind/Window: Found a brightnessLevel state try using that:  ValuetoSet: {}".format(brightness))
                    if isinstance(brightness, int):
                        self.device_list_internal[checkindex]["accessory"].set_covering_state(brightness, None)
            elif "onOffState" in updated_device.states:
                ## use brightness and calculate onOff first, if no brightness because of device - use on off and 100/0
                ## Inverse can be actioned at the accessory level
                if updated_device.states['onOffState'] != original_device.states['onOffState']:
                    newstate = updated_device.states["onOffState"]
                    if self.debug2:
                        self.logger.debug("Blind/Window: Defaulting to onOffState Check: NewState of Device:{} & State: {} ".format(updated_device.name, newstate))
                    self.device_list_internal[checkindex]["accessory"].set_covering_state(None, updated_device.states["onOffState"])

        if str(updateddevice_subtype) == "WhiteTempLightBulb":
            ## tunable white, no colour: colour temperature only
            white = HKutils.convert_to_float(updated_device.states.get("whiteTemperature")) or 0
            if white > 0 and updated_device.states.get("whiteTemperature") != original_device.states.get("whiteTemperature"):
                self.device_list_internal[checkindex]["accessory"].char_color_temp.set_value(HKutils.color_temperature_kelvin_to_mired(white))
        if str(updateddevice_subtype) in ("HueLightBulb", "LightBulb", "ColorTempLightBulb", "WhiteTempLightBulb"):
            if "brightnessLevel" in updated_device.states:
                if updated_device.states['brightnessLevel'] != original_device.states['brightnessLevel']:
                    brightness = updated_device.states["brightnessLevel"]
                    if self.debug2:
                        self.logger.debug("Found a brightnessLevel state try using that:  ValuetoSet: {}".format(brightness))
                    if isinstance(brightness, int):
                        self.device_list_internal[checkindex]["accessory"].Brightness.set_value(brightness)
                        self.device_list_internal[checkindex]["accessory"].HomeKitBrightnessLevel = brightness

        if str(updateddevice_subtype) in ( "HueLightBulb", "ColorTempLightBulb"):
            # remove specific hue stuff, huelevel wrong and better to go one lower to indigo dimmer
            if 'redLevel' in updated_device.states:  # and 'hue' not in updated_device.states:  ### if Hue - set with hue as above, if no hue use RGB here...  done- could move to RGB for all given HueLights...
                ##   use redLevel as check for all if has redLevel, will have greenLevel & blueLevel no need to check for all
                if updated_device.supportsRGB:  # has to otherwise wouldnt be huelightbulb - except for User Forcing - keep check
                    if updated_device.states['redLevel'] != original_device.states["redLevel"] or updated_device.states['blueLevel'] != original_device.states["blueLevel"] or updated_device.states['greenLevel'] != original_device.states["greenLevel"]:
                        ## check any updated, don't worry about state/brighgtess other changes
                        red = updated_device.states['redLevel']
                        green = updated_device.states['greenLevel']
                        blue = updated_device.states['blueLevel']
                        hsvReturned = colorsys.rgb_to_hsv(red / 100, green / 100, blue / 100)
                        # rgbReturned = colorsys.hsv_to_rgb(huetoSet / 360.0, saturationtoSet / 100.0, 1)
                        if self.debug2:
                            self.logger.debug("Found updated Red/Green/Blue Level & Converted/Returned HSV data: {}".format(hsvReturned))
                        if len(hsvReturned) >= 1:
                            self.device_list_internal[checkindex]["accessory"].Hue.set_value(hsvReturned[0] * 360)
                            self.device_list_internal[checkindex]["accessory"].Saturation.set_value(hsvReturned[1] * 100)
                    elif "whiteTemperature" in updated_device.states:
                        if updated_device.supportsWhiteTemperature:
                        ## add check for whiteTemp supported - although won't be picked up by Hue...
                            if updated_device.states["whiteTemperature"] != original_device.states["whiteTemperature"] and (HKutils.convert_to_float(updated_device.states["whiteTemperature"]) or 0) > 0:   ## 0 = not reported (divided by zero)
                                ## colortemp changed.
                                mired = HKutils.color_temperature_kelvin_to_mired(updated_device.states["whiteTemperature"])
                                if self.debug2:
                                    self.logger.debug("Found WhiteTemp Changed, converting to mired == {}".format(mired))
                                hue, saturation = HKutils.color_temperature_to_hs(HKutils.color_temperature_mired_to_kelvin(mired))
                                self.device_list_internal[checkindex]["accessory"].Hue.set_value(round(hue, 0))
                                self.device_list_internal[checkindex]["accessory"].Saturation.set_value(round(saturation, 0))
                                ## check for device state change in colorMode - below checks hue ?
                                ## Not sure others - if not present will delay inteface update
                                self.device_list_internal[checkindex]["accessory"].char_color_temp.set_value(round(mired, 0))
                    ## if huebulb and colorMode change notify
                    if "colorMode" in updated_device.states:
                        if updated_device.supportsWhiteTemperature and updated_device.supportsRGB:
                            if updated_device.states["colorMode"] != original_device.states["colorMode"]:
                                ## there has been a change in color mode
                                ## should update
                                if self.debug2:
                                    self.logger.debug("ColorMode has changed sending Notify to Hue,Sat, and ColorTemp.  New Mode {}".format(updated_device.states["colorMode"]))
                                self.device_list_internal[checkindex]["accessory"].Hue.notify()
                                self.device_list_internal[checkindex]["accessory"].Saturation.notify()
                                self.device_list_internal[checkindex]["accessory"].char_color_temp.notify()

        if "onOffState" in updated_device.states and str(updateddevice_subtype) not in ("Blind", "Window","Door","TemperatureSensor", "HumiditySensor", "LightSensor"):   ## work around to remnove this TODO
            if updated_device.states['onOffState'] != original_device.states['onOffState']:
                newstate = updated_device.states["onOffState"]
                if self.debug2:
                    self.logger.debug("onOffState Check: NewState of Device:{} & State: {} ".format(updated_device.name, newstate))
                if this_is_debug_device:
                    self.logger.warning("onOffState Check: NewState of Device:{} & State: {} ".format(updated_device.name, newstate))
                self.device_list_internal[checkindex]["accessory"].char_on.set_value(newstate)

    ## TODO consider move to Que model and thread setter out
    def Plugin_setter_callback(self, accessoryself, statetoReturn, valuetoSet):
        try:
            if self.debug5:
                self.logger.debug("Plugin Setter Callback Called")
                self.logger.debug("Indigo DeviceID {}".format(accessoryself.indigodeviceid))
                self.logger.debug("State Wished:" + str(statetoReturn))
                self.logger.debug(f"Char_Values {type(valuetoSet)} to Set: {valuetoSet}")
            stateList = []
            #   dev.updateStatesOnServer(stateList)
            indigodevice = self.return_deviceorAG(accessoryself.indigodeviceid)  # .devices[accessoryself.indigodeviceid]

            if type(indigodevice) == indigo.ActionGroup:
                if self.debug5:
                    self.logger.debug("Found action group - turning on")
                if "On" in valuetoSet:
                    if valuetoSet["On"] == 1:
                        indigo.actionGroup.execute(accessoryself.indigodeviceid)
                elif "Active" in valuetoSet:
                    if valuetoSet["Active"] == 1:
                        indigo.actionGroup.execute(accessoryself.indigodeviceid)
                return  ## nothing more to do here

            if str(statetoReturn) == "Thermostat_state":
                unit = indigodevice.pluginProps.get("HomeKit_tempSelector", False)
                ## need device to see if Cool or Heat to know what Target is referring to
                # {'TargetTemperature': 22.5, 'CoolingThresholdTemperature': 24, 'HeatingThresholdTemperature': 21}
                # {'TargetTemperature': 21.5}
                '''
                Current
                     "Cool": 2,
                     "Heat": 1,
                     "Off": 0
                Target
                    "Auto": 3,
                    "Cool": 2,
                    "Heat": 1,
                    "Off": 0
                '''
                listHvacModes = {0: indigo.kHvacMode.Off,
                                 1: indigo.kHvacMode.Heat,
                                 2: indigo.kHvacMode.Cool,
                                 3: indigo.kHvacMode.HeatCool}

                if self.debug5:
                    self.logger.debug("Thermostat Device State")
                heat_only = getattr(accessoryself, "heat_only", False)
                if heat_only and valuetoSet.get("TargetHeatingCoolingState") in (2, 3):
                    ## Heat-only: Siri still asks for Auto (or Cool) when changing the temperature. Treat it as Heat (as HA does).
                    valuetoSet["TargetHeatingCoolingState"] = 1
                    accessoryself.char_target_heat_cool.set_value(1)
                if getattr(accessoryself, "no_auto", False) and valuetoSet.get("TargetHeatingCoolingState") == 3:
                    ## No Auto mode: Siri still asks for Auto (e.g. "turn on"). Stay in Heat or Cool; if off, heat or
                    ## cool by whether the room is below or above the target (as HA does).
                    mode = getattr(indigodevice, "hvacMode", None)
                    if mode in (indigo.kHvacMode.Heat, indigo.kHvacMode.ProgramHeat):
                        wanted = 1
                    elif mode in (indigo.kHvacMode.Cool, indigo.kHvacMode.ProgramCool):
                        wanted = 2
                    else:
                        current = accessoryself.char_current_temp.value
                        target = valuetoSet.get("TargetTemperature", accessoryself.char_target_temp.value)
                        wanted = 2 if current > target else 1
                    self.logger.info("{}: has no Auto mode - HomeKit's Auto set as {}".format(indigodevice.name, "Cool" if wanted == 2 else "Heat"))
                    valuetoSet["TargetHeatingCoolingState"] = wanted
                    accessoryself.char_target_heat_cool.set_value(wanted)
                if hasattr(indigodevice, "hvacMode"):
                    currentMode = self._thermo_mode(indigodevice)   ## programmed modes count as their plain mode (HomeKit could change nothing in them)
                    newMode = currentMode
                    if heat_only and valuetoSet.get("TargetHeatingCoolingState") == 1 and currentMode not in (indigo.kHvacMode.Off, indigo.kHvacMode.Cool, indigo.kHvacMode.ProgramCool):
                        valuetoSet.pop("TargetHeatingCoolingState")   ## already heating (Heat, Auto or a program): leave its mode alone
                    if "TargetHeatingCoolingState" in valuetoSet:
                        ## Wants to change state of thermostat - do that first and then
                        modewished = valuetoSet["TargetHeatingCoolingState"]
                        indigomodewished = listHvacModes[modewished]
                        # 0 = off, 1- heat, 2 cool, 3 auto
                        if self.debug5:
                            self.logger.debug("CurrentMode: {}, and wished Mode:{} and indigo Mode: {} ".format(currentMode, modewished, indigomodewished))
                        if currentMode == indigo.kHvacMode.Off and modewished in (1, 2, 3):
                            indigo.thermostat.setHvacMode(accessoryself.indigodeviceid, value=indigomodewished)
                            newMode = indigomodewished
                        elif currentMode == indigo.kHvacMode.Cool and modewished in (0, 1, 3):
                            indigo.thermostat.setHvacMode(accessoryself.indigodeviceid, value=indigomodewished)
                            newMode = indigomodewished
                        elif currentMode == indigo.kHvacMode.Heat and modewished in (0, 2, 3):
                            indigo.thermostat.setHvacMode(accessoryself.indigodeviceid, value=indigomodewished)
                            newMode = indigomodewished
                        elif currentMode == indigo.kHvacMode.HeatCool and modewished in (0, 1, 2):
                            indigo.thermostat.setHvacMode(accessoryself.indigodeviceid, value=indigomodewished)
                            newMode=indigomodewished
                        ## call Thermostat device to update target and values
                        if currentMode != newMode:
                            if self.debug5:
                                self.logger.debug("Thermostat Device has been changed, updating all temp targets/setpoints")
                            if 'setpointCool' in indigodevice.states:
                                setpointcool = indigodevice.states['setpointCool']
                                setpointheat = indigodevice.states['setpointHeat']
                                if indigomodewished == indigo.kHvacMode.Off:
                                    pass
                                elif indigomodewished == indigo.kHvacMode.Heat:
                                    ## set targettemp to setpointHeat
                                    accessoryself.set_temperature(HKutils.convert_to_float(setpointheat), "target")
                                elif indigomodewished == indigo.kHvacMode.Cool:
                                    ## set targettemp to setpointHeat
                                    accessoryself.set_temperature(HKutils.convert_to_float(setpointcool), "target")
                                elif indigomodewished == indigo.kHvacMode.HeatCool:
                                    ## set targettemp to setpointHeat
                                    accessoryself.set_temperature(HKutils.convert_to_float(setpointcool), "coolthresh")
                                    accessoryself.set_temperature(HKutils.convert_to_float(setpointheat), "heatthresh")

                    if "TargetTemperature" in valuetoSet or "HeatingThresholdTemperature" in valuetoSet or "CoolingThresholdTemperature" in valuetoSet:
                        if "TargetTemperature" in valuetoSet:
                            currentMode = newMode
                            target_temp = valuetoSet['TargetTemperature']
                            if unit:  ## if F select will need to convert
                                target_temp = HKutils.celsius_to_fahrenheit(target_temp)  ## Homekit always in Celsius so if using F convert back. for Indigo.
                                if self.debug5:
                                    self.logger.debug("TargetTemperature found and converted to {}".format(target_temp))
                            if heat_only:
                                if self.debug5:
                                    self.logger.debug("Heat-only thermostat: setting HeatSetPoint to {}".format(target_temp))
                                self._thermo_setpoint(accessoryself, indigodevice, "heat", target_temp, "target")
                            elif currentMode == indigo.kHvacMode.Off:
                                ## ignore everything?
                                pass
                            elif currentMode == indigo.kHvacMode.Cool:
                                if self.debug5:
                                    self.logger.debug("Mode kHvac Cool setting CoolSetpoint to {}".format(target_temp))
                                self._thermo_setpoint(accessoryself, indigodevice, "cool", target_temp, "target")
                            elif currentMode == indigo.kHvacMode.Heat:
                                if self.debug5:
                                    self.logger.debug("Mode kHvac Heat setting HeatSetPoint to {}".format(target_temp))
                                self._thermo_setpoint(accessoryself, indigodevice, "heat", target_temp, "target")
                        if newMode == indigo.kHvacMode.HeatCool:
                            if "CoolingThresholdTemperature" in valuetoSet:
                                cooltarget = valuetoSet["CoolingThresholdTemperature"]
                                if unit:  ## if F select will need to convert
                                    cooltarget = HKutils.celsius_to_fahrenheit(cooltarget)
                                if self.debug5:
                                    self.logger.debug("Mode kHvac Auto, using CoolingThreshold Temp and setting CoolSetpoint to {}".format(cooltarget))
                                self._thermo_setpoint(accessoryself, indigodevice, "cool", cooltarget, "coolthresh")
                            if "HeatingThresholdTemperature" in valuetoSet:
                                heattarget = valuetoSet["HeatingThresholdTemperature"]
                                if unit:  ## if F select will need to convert
                                    heattarget = HKutils.celsius_to_fahrenheit(heattarget)
                                if self.debug5:
                                    self.logger.debug("Mode kHvac Auto, using HeatingThreshold Temp and setting HeatPoint to {}".format(heattarget))
                                self._thermo_setpoint(accessoryself, indigodevice, "heat", heattarget, "heatthresh")

            elif statetoReturn == "lockState":
                if "onOffState" in indigodevice.states:
                    if indigodevice.onState:
                        ## Device On
                        if isinstance(valuetoSet, list):  # device already On
                            if "LockTargetState" in valuetoSet:
                                if valuetoSet["LockTargetState"] == 1:
                                    if self.debug5:
                                        self.logger.debug("Setter.  Lockstate. List : Device already Locked.  But regardless given lock - I will resend. ")
                                    indigo.device.turnOn(accessoryself.indigodeviceid)
                                    accessoryself.char_target_state.set_value(1)
                                    #accessoryself.char_current_state.set_value(1)
                                else:  # TargetLockState exisits here
                                    if self.debug5:
                                        self.logger.debug("Device On and wishes to be Unlocked turning Off.")
                                    indigo.device.turnOff(accessoryself.indigodeviceid)
                                    accessoryself.char_target_state.set_value(0)
                                    #accessoryself.char_current_state.set_value(1)
                        elif isinstance(valuetoSet, int):
                            if valuetoSet == 1:
                                if self.debug5:
                                    self.logger.debug("Setter.  Lockstate: Int Device already Locked. But Given Lock will send command.")
                                indigo.device.turnOn(accessoryself.indigodeviceid)
                                accessoryself.char_target_state.set_value(1)  #
                                #accessoryself.char_current_state.set_value(1)
                            else:  # ==0 presumably exisits here
                                if self.debug5:
                                    self.logger.debug("Device On and wishes to be Unlocked turning Off.")
                                indigo.device.turnOff(accessoryself.indigodeviceid)
                    else:  ## Indigo Device Off Reverse - should function this.
                        ## Indigo Device is OFF
                        if isinstance(valuetoSet, list):
                            if "LockTargetState" in valuetoSet:
                                if valuetoSet["LockTargetState"] == 1:
                                    if self.debug5:
                                        self.logger.debug("Device command to Lock")
                                    indigo.device.turnOn(accessoryself.indigodeviceid)
                                else:
                                    if self.debug5:
                                        self.logger.debug("Device Unlocked and wishes to be Unlocked. Repeating.")
                                    indigo.device.turnOff(accessoryself.indigodeviceid)
                                    accessoryself.char_target_state.set_value(0)
                            else:
                                if self.debug5:
                                    self.logger.debug(f"No LockTargetState found skipping.  valuetoSet: {valuetoSet}")
                        elif isinstance(valuetoSet, int):
                            ## 1 or 0 just set
                            if valuetoSet == 1:
                                if self.debug5:
                                    self.logger.debug("Setter. Lockstate. Int. Device Unlocked, command to Lock")
                                indigo.device.turnOn(accessoryself.indigodeviceid)
                                accessoryself.char_target_state.set_value(1)
                                #accessoryself.char_current_state.set_value(1)
                            else:
                                if self.debug5:
                                    self.logger.debug("Device Unlocked and wishes to be Unlocked. Repeating")
                                indigo.device.turnOff(accessoryself.indigodeviceid)
                                accessoryself.char_target_state.set_value(0)
                else:
                    if self.debug5:
                        self.logger.debug("No onOffState within Lock.. Not sure what to set.  Ending.")

            elif statetoReturn == 'valveState':
                if "onOffState" in indigodevice.states:
                    if self.debug5:
                        self.logger.debug("Found onOffState using that..")
                    if indigodevice.onState:  # device already On
                        if "Active" in valuetoSet:
                            if valuetoSet["Active"] == 1:
                                if self.debug5:
                                    self.logger.debug("Device already On.  Turning On regardless.")
                                indigo.device.turnOn(accessoryself.indigodeviceid)

                            elif valuetoSet["Active"] == 0:
                                if self.debug5:
                                    self.logger.debug("Device On and wishes to be Off turning Off.")
                                indigo.device.turnOff(accessoryself.indigodeviceid)

                        else:
                            if self.debug5:
                                self.logger.debug("No On or Active found in valuetoSet.. ending here.")
                    else:  ## device off
                        if "Active" in valuetoSet:
                            if valuetoSet["Active"] == 1:
                                if self.debug5:
                                    self.logger.debug("Device Off.  Wishing to be On.  Turning On regardless.")
                                indigo.device.turnOn(accessoryself.indigodeviceid)

                            elif valuetoSet["Active"] == 0:
                                if self.debug5:
                                    self.logger.debug("Device Off and wishes to be On turning On.")
                                indigo.device.turnOff(accessoryself.indigodeviceid)

                        else:
                            if self.debug5:
                                self.logger.debug("No On or Active found in valuetoSet.. ending here.")
                return

            if statetoReturn == "onOffState":
                # variable to share across HK devices - justturnedon
                brightnessSet = False
                # attempt to get onOffState
                if "Brightness" in valuetoSet:  ## change brightness then turn on other full bright them dim
                    ## got a on/off and a Brightness together yah - we can sort that out
                    if "brightnessLevel" in indigodevice.states:
                        if self.debug5:
                            self.logger.debug("Found a brightnessLevel state in IndigoDevice try using that:  ValuetoSet: {}".format(valuetoSet))
                        currentBrightness = indigodevice.states["brightnessLevel"]

                        if valuetoSet["Brightness"] != currentBrightness:
                            if self.debug5:
                                self.logger.debug("Brightness level differs changing..")
                            if isinstance(valuetoSet["Brightness"], int):
                                indigo.dimmer.setBrightness(accessoryself.indigodeviceid, int(valuetoSet["Brightness"]))
                                if valuetoSet["Brightness"] > 0:
                                    brightnessSet = True
                        else:  # even if not equal don't TURN ON below
                            brightnessSet = True
                if "RotationSpeed" in valuetoSet:  ## fan action, fan also uses active as below
                    if type(indigodevice) == indigo.SpeedControlDevice:
                        ## strange device, hard to test
                        ## update speed index to that set by Homekit 0-100 fits
                        if isinstance(valuetoSet["RotationSpeed"], int):
                            indigo.speedcontrol.setSpeedLevel(indigodevice.id, value=int(valuetoSet["RotationSpeed"]))
                            if int(valuetoSet["RotationSpeed"]) > 0:
                                brightnessSet = True  ## Fan speed changed so don't turn on off as well!
                    # $ else below - if not speed Control device, most likely dimmer and brightness level to = RotationSpeed
                    elif "brightnessLevel" in indigodevice.states:
                        if self.debug5:
                            self.logger.debug("Found a brightnessLevel state in IndigoDevice try using that:  ValuetoSet: {}".format(valuetoSet))
                        currentBrightness = indigodevice.states["brightnessLevel"]
                        if valuetoSet["RotationSpeed"] != currentBrightness:
                            if self.debug5:
                                self.logger.debug("RotationSpeed and brightness level differs changing..")
                            if isinstance(valuetoSet["RotationSpeed"], int):
                                indigo.dimmer.setBrightness(accessoryself.indigodeviceid, int(valuetoSet["RotationSpeed"]))
                                if valuetoSet["RotationSpeed"] > 0:
                                    brightnessSet = True  ## Fan speed changed so don't turn on off as well!
                ## still go to below if needed.
                if "onOffState" in indigodevice.states:
                    if self.debug5:
                        self.logger.debug("Found onOffState using that..")
                    if indigodevice.onState:  # device already On
                        if "On" in valuetoSet:
                            if valuetoSet["On"] == 1:
                                if brightnessSet == False:
                                    if self.debug5:
                                        self.logger.debug("Device already On.  Turning On regardless.")
                                    indigo.device.turnOn(accessoryself.indigodeviceid)
                            elif valuetoSet["On"] == 0:
                                if self.debug5:
                                    self.logger.debug("Device On and wishes to be Off turning Off.")
                                indigo.device.turnOff(accessoryself.indigodeviceid)
                        elif "Active" in valuetoSet:
                            if valuetoSet["Active"] == 1:
                                if brightnessSet == False:
                                    if self.debug5:
                                        self.logger.debug("Device already On.  Turning On regardless.")
                                    indigo.device.turnOn(accessoryself.indigodeviceid)
                            elif valuetoSet["Active"] == 0:
                                if self.debug5:
                                    self.logger.debug("Device On and wishes to be Off turning Off.")
                                indigo.device.turnOff(accessoryself.indigodeviceid)
                        else:
                            if self.debug5:
                                self.logger.debug("No On or Active found in valuetoSet.. ending here.")
                    else:  ## Indigo Device Off Reverse - should function this.
                        ## Indigo Device is OFF
                        if "On" in valuetoSet:
                            if valuetoSet["On"] == 1:
                                if brightnessSet == False:  ## Negative logic so those no brightness devices still turnOn
                                    ## If I have just set Brightness to greater than 0 don't turn on as that setts brightness to 100%
                                    if self.debug5:
                                        self.logger.debug("Device Off, command to turn on")
                                    indigo.device.turnOn(accessoryself.indigodeviceid)
                            else:
                                if self.debug5:
                                    self.logger.debug("Device Off and wishes to be Off. Repeat")
                                indigo.device.turnOff(accessoryself.indigodeviceid)
                        elif "Active" in valuetoSet:
                            if valuetoSet["Active"] == 1:
                                if brightnessSet == False:  ## Negative logic so those no brightness devices still turnOn
                                    ## If I have just set Brightness to greater than 0 don't turn on as that setts brightness to 100%
                                    if self.debug5:
                                        self.logger.debug("Device Off, command to turn on")
                                    indigo.device.turnOn(accessoryself.indigodeviceid)
                            else:
                                if self.debug5:
                                    self.logger.debug("Device Off and wishes to be Off. Repeat")
                                indigo.device.turnOff(accessoryself.indigodeviceid)

                else:  ## Button switchs action groups etc
                    ## asked to return onOffState but doesn't exist in IndigoDevice states
                    ## if device just turn off/on and see
                    ## if AG just run
                    if type(indigodevice) == indigo.ActionGroup:
                        if self.debug5:
                            self.logger.debug("Found action group - turning on")
                        if "On" in valuetoSet:
                            if valuetoSet["On"] == 1:
                                indigo.actionGroup.execute(accessoryself.indigodeviceid)
                    elif type(indigodevice) == indigo.MultiIODevice:
                        ## Insteon likely Garage Door device
                        ## How are we getter value
                        if "On" in valuetoSet:
                            if valuetoSet["On"] == 1:  ## This runs when garage door is open, i.e. binaryInput1 = off
                                if self.debug5:
                                    self.logger.debug("I/O Device valuetoSet is 1")
                                indigo.iodevice.setBinaryOutput(accessoryself.indigodeviceid, index=0, value=True)
                            elif valuetoSet["On"] == 0:  ## This runs when garage door is closed, i.e. binaryInput1 = on
                                if self.debug5:
                                    self.logger.debug("I/O Device valuetoSet is 0")
                                indigo.iodevice.setBinaryOutput(accessoryself.indigodeviceid, index=0, value=True)
                    else:
                        if "On" in valuetoSet:
                            if valuetoSet["On"] == 1:
                                indigo.device.turnOn(accessoryself.indigodeviceid)
                            elif valuetoSet["On"] == 0:  ## As currently stands this should never run as devices lacking onOffStates are recorded as activate only
                                indigo.device.turnOff(accessoryself.indigodeviceid)

            elif statetoReturn == "Hue":
                if indigodevice.supportsRGB:
                    if self.debug5:
                        self.logger.debug("Found a Hue state try using that (also using Sat)..")
                    if "Hue" in valuetoSet:
                        huetoSet = valuetoSet["Hue"]
                        ## seems that if Hue always Saturation.... not if 100%
                        if "Saturation" in valuetoSet:
                            saturationtoSet = valuetoSet["Saturation"]
                        else:
                            saturationtoSet = 100
                    if "Hue" not in valuetoSet:
                        if self.debug5:
                            self.logger.debug("Hue setter called without a Hue value, skipping colour change.")
                    else:
                        rgbReturned = colorsys.hsv_to_rgb(huetoSet / 360.0, saturationtoSet / 100.0, 1)
                        #  rgbReturned = colorsys.hls_to_rgb(huetoSet/360,1, saturationtoSet/100)
                        if self.debug5:
                            self.logger.debug("Returned RGB data: {}".format(rgbReturned))
                            self.logger.debug("RGB:{}".format(rgbReturned))
                        if len(rgbReturned) >= 2:
                            if indigodevice.pluginId == "com.nathansheldon.indigoplugin.HueLights":
                                ## Change approach as don't like impact elsewhere.  Select for Hue ssues
                                ## When Hue plugin changes Hue of lights - sets Brightness to maximal value or RG or B
                                ## see here: https://forums.indigodomo.com/viewtopic.php?t=24035&p=196064
                                ## Hence everytime HomeKit requests a Hue change alone - brightness becomes annoyingly 100%
                                if "Brightness" in valuetoSet:
                                    deviceBrightness = int(valuetoSet["Brightness"])
                                else:
                                    #deviceBrightness = indigodevice.states["brightnessLevel"]
                                    deviceBrightness = accessoryself.HomeKitBrightnessLevel
                                indigo.dimmer.setColorLevels(accessoryself.indigodeviceid, rgbReturned[0] * 100, rgbReturned[1] * 100, rgbReturned[2] * 100 )
                                if self.debug5:
                                    self.logger.debug("HueDeviceFound: Set Color Levels of Device to R:{}  G:{}  B:{}.   Current Device Brightness:{} ".format(rgbReturned[0] * 100, rgbReturned[1] * 100, rgbReturned[2] * 100, deviceBrightness))
                                if isinstance(deviceBrightness, int):
                                    indigo.dimmer.setBrightness(accessoryself.indigodeviceid, deviceBrightness)
                                    if self.debug5:
                                        self.logger.debug("HueDeviceFound: Additional Brightness Setting. Set Brightness Separately to Brightness:{} ".format( deviceBrightness))
                                else:  # do same in case of Hue Error/no Brightness given
                                    indigo.dimmer.setColorLevels(accessoryself.indigodeviceid, rgbReturned[0] * 100, rgbReturned[1] * 100, rgbReturned[2] * 100)
                                    if self.debug5:
                                        self.logger.debug("HueDeviceFound: Missing Details, Basic. Set Color Levels of Device to R:{}  G:{}  B:{}".format(rgbReturned[0] * 100, rgbReturned[1] * 100, rgbReturned[2] * 100))
                            else:
                                indigo.dimmer.setColorLevels(accessoryself.indigodeviceid, rgbReturned[0] * 100, rgbReturned[1] * 100, rgbReturned[2] * 100)
                                if self.debug5:
                                    self.logger.debug("Set Color Levels of Device to R:{}  G:{}  B:{}".format(rgbReturned[0] * 100, rgbReturned[1] * 100, rgbReturned[2] * 100))

            elif statetoReturn == "ColorTemperature":  ## state and value named the same here..
                if self.debug5:
                    self.logger.debug("Found a ColorTemperature state try using that..")
                    # convert to kelvin
                if indigodevice.supportsWhiteTemperature:
                    kelvin = HKutils.color_temperature_mired_to_kelvin(valuetoSet["ColorTemperature"])
                    if self.debug5:
                        self.logger.debug("Setting to Temp {} Kelvin ".format(kelvin))
                    indigo.dimmer.setColorLevels(accessoryself.indigodeviceid, whiteTemperature=kelvin)
            elif statetoReturn == "Saturation":
                if "saturation" in indigodevice.states:
                    if self.debug5:
                        self.logger.debug("Found a Saturation state ignoring that..")


        except:
            self.logger.exception("Error in setter callback")

    def Plugin_getter_callback(self, accessoryself, statetoGet):

        try:

            if self.debug4:
                self.logger.debug("Plugin getter Called: Indigo DeviceID {} State {} ".format(accessoryself.indigodeviceid, statetoGet))

            indigodevice = indigo.devices[accessoryself.indigodeviceid]

            if statetoGet in ("temperature", "SensorLeak", "humidity", "LightLevel", "sensorOccupancy", "motionSensor","sensorSmoke", "SensorCarbonDioxide", "SensorCarbonMonoxide", "sensorContactSensor"):  ## this could actually be a number of options..
                ## attempt to get temperature
                ## Use the saved device to figure out what State to return..
                ## now where is that saved device info gone...
                ## should remain in internal device list, iter that and pull the Sensor state using...
                ## Can use this for every sensor -- will need to check for correct values otherwise HK == crash
                checkindex = self._own_index(indigodevice.id)
                if checkindex != None:
                    sensortouse = self.device_list_internal[checkindex]["devicesensor"]
                else:
                    self.logger.debug("Plugin getter Called: Indigo DeviceID {} State {} ".format(accessoryself.indigodeviceid, statetoGet))
                    return
                ## First check if sensor device and then easy - use sensorValue
                if self.debug4:
                    self.logger.debug(f"Checking: Type:IndigoDevice {type(indigodevice)} {statetoGet=} and {sensortouse=}")
                if type(indigodevice) == indigo.SensorDevice:
                    ## should default to selected state
                    if sensortouse not in ("sensorValue", "onOffState"):
                        if sensortouse in indigodevice.states:
                            sensorvalue = HKutils.convert_to_float(indigodevice.states[sensortouse])
                            if type(sensorvalue) in (float, int):
                                if sensorvalue > 100000:  ## should be hit by LightSensor or really really hot days...
                                    sensorvalue = 100000
                            if self.debug4:
                                self.logger.debug("Device {} + SensorValue:{} + type(sensorValue) {}".format(indigodevice.name, sensorvalue, type(sensorvalue)))
                            return sensorvalue  # indigodevice.states[sensortouse]
                    if sensortouse == "onOffState":
                        if "onOffState" in indigodevice.states:
                            if self.debug4:
                                self.logger.debug("Found onOffState using that..")
                            return indigodevice.states["onOffState"]
                    if "sensorValue" in indigodevice.states:
                        if self.debug4:
                            self.logger.debug(f"SensorValue:  {indigodevice.states['sensorValue']}")
                        if indigodevice.states["sensorValue"] != None:
                            sensorvalue = indigodevice.states["sensorValue"]
                            if self.debug4:
                                self.logger.debug(f"Found a Sensor value {sensorvalue}, using that")
                            if type(sensorvalue) in (float, int):
                                if sensorvalue > 100000:  ## should be hit by LightSensor or really really hot days...
                                    sensorvalue = 100000  ## true / false results thought... should never be greater but will be less than... should be okay
                            return sensorvalue
                        else:
                            ##  sensortouse likely blank, and sensorValue None
                            if "onOffState" in indigodevice.states:
                                if self.debug4:
                                    self.logger.debug("Found onOffState using that..")
                                return indigodevice.states["onOffState"]
                    else:
                     ##  sensortouse likely blank, and sensorValue None
                        if "onOffState" in indigodevice.states:
                            if self.debug4:
                                self.logger.debug("Found onOffState using that..")
                            return indigodevice.states["onOffState"]
                ## else check internal list for sensor State that we wish to return back
                else:  ## if another device use the selectred state
                    if sensortouse != "":
                        if sensortouse in indigodevice.states:
                            sensorvalue = indigodevice.states[sensortouse]
                            if type(sensorvalue) in (float, int):
                                if sensorvalue > 100000:  ## should be hit by LightSensor or really really hot days...
                                    sensorvalue = 100000
                            if self.debug4:
                                self.logger.debug("Device {} + SensorValue:{} + type(sensorValue) {}".format(indigodevice.name, sensorvalue, type(sensorvalue)))
                            return sensorvalue  # indigodevice.states[sensortouse]
                    else:
                        if "onOffState" in indigodevice.states:
                            if self.debug4:
                                self.logger.debug("SensortoUse Empty and found onOffState using that..")
                            return indigodevice.states["onOffState"]

            if statetoGet == "onOffState":
                # attempt to get onOffState
                if "onOffState" in indigodevice.states:
                    if self.debug4:
                        self.logger.debug("Found onOffState using that..")
                    return indigodevice.states["onOffState"]

            elif statetoGet == "windowCovering":
                if "brightnessLevel" in indigodevice.states:
                    if self.debug4:
                        self.logger.debug("Found a brightnessLevel state try using that, for WindowCovering..")
                    return indigodevice.states["brightnessLevel"],None
                elif "onOffState" in indigodevice.states:
                    newstate = indigodevice.states["onOffState"]
                    if self.debug4:
                        self.logger.debug("Blind: Defaulting to onOffState using onOffState {} ".format(newstate))
                    return None,newstate

            elif statetoGet == "windowAlone":
                if "brightnessLevel" in indigodevice.states:
                    if self.debug4:
                        self.logger.debug("Window: Found a brightnessLevel state try using that, for WindowCovering..")
                    return indigodevice.states["brightnessLevel"],None
                elif "onOffState" in indigodevice.states:
                    newstate = indigodevice.states["onOffState"]
                    if self.debug4:
                        self.logger.debug("Window: Defaulting to onOffState using onOffState {} ".format(newstate))
                    return None,newstate

            elif statetoGet == "garageDoorState":
                for stateName in ("doorState", "onOffState", "binaryInput1"):  # ordered by preference
                    if stateName in indigodevice.states:  # choose the first match
                        doorState = HomeKitDevices.GarageDoor.door_state(indigodevice.states[stateName]) if stateName == "doorState" else int(bool(indigodevice.states[stateName]))
                        if doorState is None:
                            continue   ## unreadable doorState: the next state
                        if self.debug4:
                            self.logger.debug(f"Found {stateName=} using that., converted to {doorState}")
                        return (0, 1, 2, 3, 4, 2)[doorState]     # Return HomeKit currentDoorState (0-4)

            elif statetoGet == "lockState":
                if "onOffState" in indigodevice.states:
                    if self.debug4:
                        self.logger.debug("lockState: Found onOffState using that..")
                    return indigodevice.states["onOffState"]

            elif statetoGet == "Hue":
                # hue often wrong in HueLights and better to go basic and down to diimmer class anyway..
                # if "hue" in indigodevice.states:

                #     if self.debug4:
                #         self.logger.debug("Found a Hue state try using that..")
                #     return indigodevice.states["hue"]
                if "redLevel" in indigodevice.states:
                    ## calculate the Hue
                    red = indigodevice.states['redLevel']
                    green = indigodevice.states['greenLevel']
                    blue = indigodevice.states['blueLevel']
                    hsvReturned = colorsys.rgb_to_hsv(red / 100, green / 100, blue / 100)
                    if self.debug4:
                        self.logger.debug("Calculated HSV data: {}".format(hsvReturned))
                    if len(hsvReturned) >= 1:
                        return hsvReturned[0] * 360

            elif statetoGet == "Saturation":
                # if "saturation" in indigodevice.states:
                #     if self.debug4:
                #         self.logger.debug("Found a Saturation state try using that..")
                #     return indigodevice.states["saturation"]
                if "redLevel" in indigodevice.states:
                    ## calculate the Hue
                    red = indigodevice.states['redLevel']
                    green = indigodevice.states['greenLevel']
                    blue = indigodevice.states['blueLevel']
                    hsvReturned = colorsys.rgb_to_hsv(red / 100, green / 100, blue / 100)
                    if self.debug4:
                        self.logger.debug("Calculated HSV data: {}".format(hsvReturned))
                    if len(hsvReturned) >= 1:
                        return hsvReturned[1] * 100  ## = saturdation

            elif statetoGet == "Brightness":
                if "brightnessLevel" in indigodevice.states:
                    if self.debug4:
                        self.logger.debug("Found a brightnessLevel state try using that..")
                    return indigodevice.states["brightnessLevel"]

            elif statetoGet == "Thermostat_temp":
                if hasattr(indigodevice, "temperatures"):
                    if self.debug4:
                        self.logger.debug(f"Checking Thermostat temp (found temperatures) against device: {indigodevice.name}")  ## double check here in
                    listtemps = indigodevice.temperatures
                    if self.debug4:
                        self.logger.debug(f"Checking Thermostat temp List temperatures: {listtemps}")  ## double check here in
                    if isinstance(listtemps, list):
                        if not listtemps:  ## Check for empty List, Len(listtemps)=0, DivisionZero in that case
                            return 0  ## return 0 or None.  Getter changes None to 0?
                        else:
                            temptosend = sum(listtemps) / len(listtemps)  ##avreturn 0
                    elif isinstance(listtemps, (float, int)):
                        temptosend = listtemps
                    else:
                        temptosend = 1.3
                    if self.debug4:
                        self.logger.debug("Updating Temperature to {}".format(temptosend))
                    return temptosend

            elif statetoGet == "Thermostat_target_temp":
                if getattr(accessoryself, "heat_only", False) and 'setpointHeat' in indigodevice.states:
                    return indigodevice.states['setpointHeat']   ## heat-only: the heat setpoint is the target, whatever the mode
                mode = self._thermo_mode(indigodevice)   ## programmed modes count as their plain mode
                if mode == indigo.kHvacMode.HeatCool and 'setpointCool' in indigodevice.states and 'setpointHeat' in indigodevice.states:
                    temptosend = (HKutils.convert_to_float(indigodevice.states['setpointCool']) + HKutils.convert_to_float(indigodevice.states['setpointHeat'])) / 2
                    if self.debug4:
                        self.logger.debug("Updating Mode Auto: Target Temperature to {}".format(temptosend))
                    return temptosend
                if mode == indigo.kHvacMode.Cool and 'setpointCool' in indigodevice.states:
                    return indigodevice.states['setpointCool']
                if mode == indigo.kHvacMode.Heat and 'setpointHeat' in indigodevice.states:
                    return indigodevice.states['setpointHeat']
                ## Off (or no setpoints): keep the last target. Returning nothing showed 0, below HomeKit's minimum
                return None
            elif statetoGet == "Thermostat_heatthresh_temp":
                if 'setpointHeat' in indigodevice.states:

                    temptosend = indigodevice.states['setpointHeat']
                    if self.debug4:
                        self.logger.debug("Heat Thresh Temp Temperature to {}".format(temptosend))
                    return temptosend
            elif statetoGet == "Thermostat_coolthresh_temp":
                if 'setpointCool' in indigodevice.states:
                    temptosend = indigodevice.states['setpointCool']
                    if self.debug4:
                        self.logger.debug("Cool Thresh Temp Temperature to {}".format(temptosend))
                    return temptosend

            elif statetoGet == "Thermostat_targetState":
                ## programmed modes count as their plain mode (they returned nothing)
                return {"Off": 0, "Heat": 1, "Cool": 2, "HeatCool": 3}[self._hc_mode_name(indigodevice)]
            elif statetoGet == "Thermostat_currentState":
                mode = self._hc_mode_name(indigodevice)
                heating = bool(indigodevice.states.get("hvacHeaterIsOn", False))
                cooling = bool(indigodevice.states.get("hvacCoolerIsOn", False))
                if self.debug4:
                    self.logger.debug(f"Getter: mode {mode}, heater on {heating}, cooler on {cooling}")
                if mode in ("Cool", "HeatCool") and cooling:
                    return 2
                if mode in ("Heat", "HeatCool") and heating:
                    return 1
                return 0

        except:
            self.logger.exception("Plugin Getter Exception")


        ## aim of this routine is to be run once with creation of the HomeKit Bridge
        ## sending back the accessory details to be stored in Dict of HomeKit devices
        ## This then can be called back to accessory

    def Plugin_addCallbacktoDeviceList(self, accessoryself):
        try:
            if self.debug4:
                self.logger.debug("Initial at Start: Setting up Accessory {}".format(accessoryself.indigodeviceid))

            check = self._own_index(accessoryself.indigodeviceid)
            # check=  next((item for item in self.device_list_internalif item["deviceid"] == ), False)
            if check != None:
                # self.logger.info("Found Key= {}".format(check))
                self.device_list_internal[check]["accessory"] = accessoryself
                # below doesn't catch those without callback == temp sensors - but they still need callback...
                self.runningAccessoryCount = self.runningAccessoryCount + 1
                self.running_deviceids.append(accessoryself.indigodeviceid)
                ## if checking and camera, add callback if DoorBell Accessory exists to same accessory as Camera...
                self.logger.debug("{}".format(accessoryself.services))
                check_doorbell = None
                for service in accessoryself.services:
                    # self.logger.error("{}".format(service.display_name))
                    if str(service.display_name) == "Doorbell":
                        check_doorbell = True
                        self.logger.debug("Found Doorbell:{}".format(service))
                if check_doorbell != None:
                    ## is DoorBell and potentially other Special == linked devices
                    self.logger.debug("Found Doorbell Service {}".format(accessoryself))
                    if accessoryself.doorbellID != None and int(accessoryself.doorbellID) != accessoryself.indigodeviceid:  ## UniFi doorbell is the camera itself
                        self.logger.debug("Found DoorBell ID in Accessory. = {} \nSearching self.device_list_internal for it..".format(accessoryself.doorbellID))
                        doorbell_ID_Found = next((i for i, item in enumerate(self.device_list_internal)   ## this camera's own linked entry
                                                  if item["deviceid"] == int(accessoryself.doorbellID) and item["subtype"] == self.LINKED_DOORBELL
                                                  and item.get("linkedcamera") == accessoryself.indigodeviceid), None)
                        if doorbell_ID_Found != None:
                            self.logger.debug(f"Check DoorBell Found: id: {accessoryself.doorbellID}")
                            self.device_list_internal[doorbell_ID_Found]["accessory"] = accessoryself
                            self.running_deviceids.append(accessoryself.doorbellID)

                if self.debug4:
                    self.logger.debug("{}".format(accessoryself))
        except:
            self.logger.exception("Error.")

    def check_activateOnly(self, deviceid):  # called by HKDevice to check nature of swtich
        if self.debug4:
            self.logger.debug("checking whether activate only nature of switch")
        indigodevice = self.return_deviceorAG(deviceid)  # indigo.devices[deviceid]
        if type(indigodevice) == indigo.ActionGroup:
            return True
        if "onOffState" in indigodevice.states:
            return False
        if indigodevice.model == "I/O-Linc Controller":
            return False
        else:
            return True

    # def manage_event(self, accessoryself):
    #     # self.logger.info("Manged Event Called")
    #     # self.logger.info("{}".format(accessoryself))
    #
    #     indigodevice = indigo.devices[accessoryself.indigodeviceid]
    #     # self.logger.info(indigodevice.states )
    #     if accessoryself.char_motion != None:
    #         if indigodevice.states["onOffState"]:
    #             # self.logger.info("Char_Motion Set Value True")
    #             accessoryself.char_motion.set_value(True)
    #         else:
    #             accessoryself.char_motion.set_value(False)
    #     # else:
    #     # accessoryself.char_temp.set_value(random.randint(18, 26))

    def validatePrefsConfigUi(self, valuesDict):

        self.debugLog(u"validatePrefsConfigUi() method called.")
        error_msg_dict = indigo.Dict()
        try:
            self.low_battery_threshold = int(valuesDict.get("batterylow", 20))
        except ValueError:
            self.logger.info("Please set Battery Low Percentage to a number.  Defaulting to 20%")
            self.low_battery_threshold = 20
            valuesDict['batterylow'] = 20
        try:
            self.camera_refresh_max_time = int(valuesDict.get("cameratime", 30))
        except ValueError:
            self.logger.info("Please set Camera Refresh time to a number/integer. Defaulting to 30 seconds")
            self.camera_refresh_max_time = 30
            valuesDict['cameratime'] = 30
        try:
            self.camera_passive_time = int(valuesDict.get("cameraupdate", 30))
        except ValueError:
            self.logger.info("Please set Passive Camera Update time to a number/integer. Defaulting to 60 minutes")
            self.camera_passive_time = 60
            valuesDict['cameraupdate'] = 60
        try:
            self.camera_passive_width = int(valuesDict.get("cameraupdate_width", 1280))
        except ValueError:
            self.logger.info("Please set Camera Update Width to a number/integer. Defaulting to 1280 pixels")
            self.camera_passive_width = 1280
            valuesDict['cameraupdate_width'] = 1280
        try:
            self.debugDeviceid = int(valuesDict.get("debugDeviceid", -3))
        except ValueError:
            self.debugDeviceid = -3
        return (True, valuesDict)

        ## Generate QR COde for Homekit and open Web-Browser to display - is a PNG

    def showQRcode(self, values_dict, type_id="", dev_id=None):
        # self.logger.debug("{} & dev_id {}".format(values_dict,dev_id))
        device = self.return_deviceorAG(int(dev_id))  ## device or AG
        if device == None:
            self.logger.error("Error Saving this device.")
            return
        self.logger.debug("Show QR Code.  Saving Http page.")
        try:
            if device.states["QRCode"] != None:
                # rebuild the page on the fly here - otherwise when name is changed won't update.
                with open("QRCode.html", "w", encoding="utf-8") as QRhttp:
                    QRhttp.write(self._build_qr_page(device))
                    filepath = os.path.realpath(QRhttp.name)
                self.logger.debug("Using path {}".format(filepath))
                self.sleep(0.5)
                webbrowser.open_new('file://' + filepath)
            else:
                self.logger.info("No QR Code found as yet.")
        except (AttributeError, KeyError):
            self.logger.info("No QR Code found as yet.")

    def _build_qr_page(self, device):
        """Self-contained pairing page: wiki banner + icon (embedded so it works offline),
        the bridge QR code, setup code, pairing state and steps."""
        import base64
        import html
        import re

        def embed(name, mime):
            try:
                with open(os.path.join(self.pluginPath, "..", "Resources", "qrpage", name), "rb") as image_file:
                    return f"data:{mime};base64," + base64.b64encode(image_file.read()).decode()
            except OSError:
                self.logger.debug(f"QR page image {name} not found", exc_info=True)
                return ""

        qr_html = str(device.states.get("QRCode", ""))
        qr_match = re.search(r"data:image/png;base64,[A-Za-z0-9+/=]+", qr_html)
        qr_src = qr_match.group(0) if qr_match else ""
        pincode = html.escape(str(device.states.get("pincode", "")))
        name = html.escape(device.name)
        banner = embed("banner.jpg", "image/jpeg")
        icon = embed("icon.png", "image/png")

        ## Pairing state from the running driver for this bridge
        driver = None
        uniqueID = str(device.pluginProps.get("bridgeUniqueID", ""))
        for running in list(self.driver_multiple):
            if running is not None and str(running.indigodeviceid) == uniqueID:
                driver = running
        if driver is None:
            status_class, status_text = "off", "Bridge not running"
            status_hint = "Start (enable) this bridge device first.  The code below is only valid while the bridge is running."
        elif driver.state.paired:
            status_class, status_text = "paired", "Already paired with a Home"
            status_hint = ("This bridge is already in a Home and cannot be added again as it is.  To re-add it, first remove it in the Home app "
                           "(or use plugin menu Reset Accessory / Bridge), then scan again.")
        else:
            status_class, status_text = "ready", "Ready to add"
            status_hint = "This bridge is waiting to be added to the Home app."

        banner_html = f'<img class="banner" src="{banner}" alt="HomeKitLink Siri: bring Indigo devices into HomeKit">' if banner else ""
        icon_html = f'<img src="{icon}" alt="">' if icon else ""
        qr_block = f'<img class="qr" src="{qr_src}" alt="HomeKit setup QR code">' if qr_src else '<div class="qr missing">QR code not available yet</div>'

        return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{name} · HomeKitLink Siri</title>
<link rel="icon" href="{icon}">
<style>
  :root {{
    color-scheme: dark;
    --bg: #07061a; --card: rgba(255,255,255,0.045); --line: rgba(150,120,255,0.28);
    --text: #f3f1ff; --muted: #aaa4cc; --blue: #3fa9ff; --violet: #b14cff;
    --ok: #3ddc97; --warn: #ffb547; --off: #8a86a6;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 24px 16px 40px; color: var(--text);
    font: 15px/1.55 -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Arial, sans-serif;
    background: radial-gradient(1200px 600px at 15% -10%, rgba(63,169,255,0.18), transparent 60%),
                radial-gradient(900px 500px at 100% 0%, rgba(177,76,255,0.20), transparent 60%), var(--bg);
    min-height: 100vh;
  }}
  .wrap {{ max-width: 960px; margin: 0 auto; }}
  .banner {{ width: 100%; aspect-ratio: 1774 / 428; object-fit: cover; object-position: top center;
            border-radius: 16px; border: 1px solid var(--line); display: block;
            box-shadow: 0 0 40px rgba(120,80,255,0.25); }}
  .rule {{ height: 2px; margin: 22px 0; border: 0;
          background: linear-gradient(90deg, transparent, var(--blue), var(--violet), transparent); }}
  .card {{ display: grid; grid-template-columns: minmax(0, 340px) minmax(0, 1fr); gap: 32px; align-items: start;
          background: var(--card); border: 1px solid var(--line); border-radius: 20px; padding: 28px; }}
  .qrbox {{ background: #fff; border-radius: 18px; padding: 14px; box-shadow: 0 0 0 1px var(--line), 0 0 36px rgba(63,169,255,0.25); }}
  .qr {{ width: 100%; height: auto; display: block; image-rendering: pixelated; }}
  .qr.missing {{ aspect-ratio: 1; display: grid; place-items: center; color: #555; font-weight: 600; }}
  .head {{ display: flex; align-items: center; gap: 14px; margin-bottom: 6px; }}
  .head img {{ width: 52px; height: 52px; }}
  .eyebrow {{ letter-spacing: 0.22em; text-transform: uppercase; font-size: 12px; color: var(--muted); }}
  h1 {{ margin: 0; font-size: 26px; line-height: 1.2; font-weight: 700; }}
  .status {{ display: inline-flex; align-items: center; gap: 8px; margin: 14px 0 4px; padding: 6px 12px;
            border-radius: 999px; font-weight: 600; font-size: 13px; border: 1px solid currentColor; }}
  .status::before {{ content: ""; width: 8px; height: 8px; border-radius: 50%; background: currentColor; }}
  .status.ready {{ color: var(--ok); }} .status.paired {{ color: var(--warn); }} .status.off {{ color: var(--off); }}
  .hint {{ color: var(--muted); margin: 4px 0 18px; }}
  .code {{ display: inline-block; margin: 2px 0 20px; padding: 10px 18px; border-radius: 12px; background: #fff; color: #000;
          font: 700 28px/1 "SF Mono", Menlo, Consolas, monospace; letter-spacing: 0.08em; }}
  .label {{ font-size: 12px; letter-spacing: 0.18em; text-transform: uppercase; color: var(--muted); margin-bottom: 6px; }}
  ol {{ margin: 0; padding-left: 0; list-style: none; counter-reset: step; }}
  ol li {{ counter-increment: step; position: relative; padding: 0 0 12px 40px; }}
  ol li::before {{ content: counter(step); position: absolute; left: 0; top: -1px; width: 26px; height: 26px; border-radius: 50%;
                  display: grid; place-items: center; font-size: 13px; font-weight: 700;
                  background: linear-gradient(135deg, var(--blue), var(--violet)); }}
  b {{ color: #fff; }}
  .note {{ margin-top: 22px; color: var(--muted); font-size: 13px; text-align: center; }}
  @media (max-width: 720px) {{ .card {{ grid-template-columns: 1fr; padding: 20px; }} .qrbox {{ max-width: 340px; margin: 0 auto; }} }}
</style>
</head>
<body>
<div class="wrap">
  {banner_html}
  <hr class="rule">
  <div class="card">
    <div class="qrbox">{qr_block}</div>
    <div>
      <div class="head">
        {icon_html}
        <div><div class="eyebrow">HomeKitLink Siri Bridge</div><h1>{name}</h1></div>
      </div>
      <div class="status {status_class}">{status_text}</div>
      <p class="hint">{status_hint}</p>
      <div class="label">HomeKit setup code</div>
      <div class="code">{pincode or "—"}</div>
      <ol>
        <li>Open the <b>Home</b> app on your iPhone or iPad.</li>
        <li>Tap <b>+</b> (top right) → <b>Add Accessory</b>.</li>
        <li>Scan this QR code, or tap <b>More options…</b> and enter the setup code.</li>
        <li>Follow the prompts to name the bridge and assign rooms.  Your published Indigo devices will appear.</li>
      </ol>
    </div>
  </div>
  <p class="note">The setup code is created when the plugin starts and changes after each restart.  Reopen this page (Show QR Code) after restarting the plugin.</p>
</div>
</body>
</html>
'''

    def toggleDebugEnabled(self):
        """
        Toggle debug on/off.
        """
        self.debugLog(u"toggleDebugEnabled() method called.")
        if self.logLevel == logging.INFO:
            self.logLevel = logging.DEBUG
            self.indigo_log_handler.setLevel(self.logLevel)

            indigo.server.log(u'Set Logging to DEBUG')
        else:
            self.logLevel = logging.INFO
            indigo.server.log(u'Set Logging to INFO')
            self.indigo_log_handler.setLevel(self.logLevel)

        self.pluginPrefs["showDebugLevel"] = str(self.logLevel)  ## same key startup and closedPrefsConfigUi read
        return
        ## Triggers

        ###############  Device Selection Stuff  ######################

        ########################################
        # Publication management methods - used by the dialog used by customers to publish/unpublish devices to HomeKit.
        ########################################

    def published_list(self, *args, **kwargs):
        published = []
        for device in self.device_list:
            published.append((device.id, device.name))
        return published.sort(key=lambda x: x[1])

    ### callbacks from device selection menus

    def all_options_menuChanged(self, valuesDict, *args, **kwargs):  # typeId, devId):
        if self.debug8:
            self.logger.debug("all_options Menuchanged: returning valuesDict")
        return valuesDict

    LINKED_DOORBELL = "Linked-DoorBell"

    def _own_index(self, devid):
        """The device's own entry in the internal list (not a doorbell entry linked to a camera), or None."""
        return next((i for i, item in enumerate(self.device_list_internal)
                     if item["deviceid"] == devid and item["subtype"] != self.LINKED_DOORBELL), None)

    def _sync_internal_ids(self):
        """device_list_internal_idonly always lists the ids that have at least one internal entry."""
        self.device_list_internal_idonly = [item["deviceid"] for item in self.device_list_internal]

    def subtype_callback(self, valuesDict, *args, **kwargs):  # typeId, devId):
        if self.debug8:
            self.logger.debug("Subtype callback: returning valuesDict \n {}".format(valuesDict))
        return self.camera_control_callback(valuesDict)

    def camera_control_callback(self, valuesDict, *args, **kwargs):
        """Show a camera's control options only once a control device is chosen."""
        try:
            chosen = int(valuesDict.get("controlDevice", -1) or -1) > 0
        except (TypeError, ValueError):
            chosen = False
        valuesDict["controlShow"] = chosen and valuesDict.get("deviceSubtype") in self._CAMERAS
        ## Temperature steps: thermostats and air conditioners in Celsius only (Fahrenheit needs HomeKit's 0.1 steps)
        valuesDict["tempStepShow"] = (valuesDict.get("deviceSubtype") in ("Thermostat", "HeaterCooler")
                                         and str(valuesDict.get("tempSelector", False)).lower() != "true")
        return valuesDict

    def _clear_device_selection(self, valuesDict):
        """No device chosen in the bridge dialog: hide every device option (they're shown by type, and the
        dialog's values are saved with the bridge, so the last device's options would otherwise show)."""
        valuesDict["isDeviceSelected"] = False
        valuesDict["deviceId"] = ""
        valuesDict["deviceSubtype"] = ""
        valuesDict["showSubtypes"] = False
        valuesDict["showALL"] = False
        valuesDict["HomeKit_publishDevice_2"] = False
        valuesDict["controlShow"] = False
        valuesDict["tempStepShow"] = False
        return valuesDict

    def list_search(self, valuesDict, *args, **kwargs):
        """Find button: the device menu is rebuilt with the Search text applied (empty = the whole list)."""
        self._clear_device_selection(valuesDict)
        valuesDict["listSearchApplied"] = str(valuesDict.get("listSearch", "") or "").strip()
        return valuesDict

    def list_search_clear(self, valuesDict, *args, **kwargs):
        valuesDict["listSearch"] = ""
        return self.list_search(valuesDict)

    def menuChanged(self, valuesDict, *args, **kwargs):  # typeId, devId):
        if self.debug8:
            self.logger.debug("menuChanged: {}".format(valuesDict))
        return self._clear_device_selection(valuesDict)

    def action_menuChanged(self, valuesDict, *args, **kwargs):  # typeId, devId):
        if self.debug11:
            self.logger.debug("action_menuChanged: {}".format(valuesDict))

        return valuesDict
    def action_device_list_generator(self, filter="", valuesDict=None, typeId="", targetId=0):  # (self, *args, **kwargs):
        try:
            other_device_list = []
            camera_device_list = []
            devicetype = valuesDict.get("type_device", "")

            if self.debug11:
                self.logger.debug("Action Device list Generator:\n valuesDict {} \n typeId {}".format(valuesDict, typeId))

            if devicetype !="":
                for num in range(0, len(self.running_deviceids)):
                    device = self.return_deviceorAG(self.running_deviceids[num])
                    device_props = dict(device.pluginProps)
                    devicename = device_props.get("homekit-name", "")
                    deviceType = device_props.get("HomeKit_deviceSubtype", "")
                    devicesensor = device_props.get("HomeKit_deviceSensor", "")
                    try:
                        deviceBridgeID = int(device_props.get("HomeKit_bridgeUniqueID", 99))
                    except ValueError:
                        deviceBridgeID = 99
                    if self.debug11:
                        self.logger.debug("Bridge: {0:<20}: Indigo Id: {1:<20} Name: {2:<50} DeviceName: {3:<40} Type: {4:<20}".format(deviceBridgeID, device.id, device.name, devicename, deviceType))
                    if deviceType in ("BlueIrisCamera", "SecuritySpyCamera", "UniFiProtectCamera"):
                        camera_device_list.append( (device.id, devicename))

            if devicetype == "camera_doorbell":
                return camera_device_list
            elif devicetype in("camera_motion_true", "camera_motion_false") :
                return camera_device_list
            else:
                return []
        except:
            self.logger.debug("Caught Exception action device list generator", exc_info=True)

    ## Version of the external door / window state contract (hkPosition, hkPositionState, hkObstructed) that Durosity's
    ## Virtual Doors plugin asks for with executeAction("hklinkProtocolVersion", waitUntilDone=True). This build doesn't
    ## support that contract yet, so it answers 0: the companion gets an answer instead of an error, and doesn't rely
    ## on it. Answer 1 once the contract is supported.
    HKLINK_EXTERNAL_PROTOCOL_VERSION = 0

    def action_hklinkProtocolVersion(self, action):
        return self.HKLINK_EXTERNAL_PROTOCOL_VERSION

    BRIDGE_ACCESSORY_LIMIT = 149   ## HomeKit allows 150 accessories on a bridge, the bridge itself one of them

    def action_publishActionGroups(self, action, dev=None, callerWaitingForResult=None):
        """Scripts only (hidden): publish action groups to a bridge as switches, as Save in the publish dialog does,
        then restart that bridge once. props: actionGroups (ids or names), bridge (the bridge device's id or name).
        Already published ones are skipped (left as they are, wherever they are), and nothing is published past the
        bridge's accessory limit. Returns {"published": [ids], "skipped": [ids], "errors": [messages]}; names go to the log."""
        result = {"published": [], "skipped": [], "errors": []}
        names = {"published": [], "skipped": []}
        props = action.props
        bridge_ref = str(props.get("bridge", "") or "").strip()
        bridge_dev = None
        for bdev in indigo.devices.iter("self.homeKitBridgeDevice"):
            if bridge_ref in (str(bdev.id), bdev.name):
                bridge_dev = bdev
                break
        if bridge_dev is None:
            result["errors"].append("no HomeKitLink bridge '{}'".format(bridge_ref))
            self.logger.warning("Publish Action Groups: no HomeKitLink bridge '{}' (give the bridge device's name or id). Nothing was published".format(bridge_ref))
            return result
        try:
            uid = int(bridge_dev.pluginProps.get("bridgeUniqueID", 0))
        except (TypeError, ValueError):
            uid = 0
        if not uid:
            result["errors"].append("bridge '{}' has no bridge ID yet".format(bridge_dev.name))
            self.logger.warning("Publish Action Groups: bridge '{}' has no bridge ID yet (start it once). Nothing was published".format(bridge_dev.name))
            return result

        refs = props.get("actionGroups", [])
        if isinstance(refs, (str, int)):
            refs = [refs]
        room = self.BRIDGE_ACCESSORY_LIMIT - len(self._published_on(uid))
        for ref in list(refs or []):
            try:
                ag = indigo.actionGroups[int(ref)] if str(ref).strip().isdigit() else indigo.actionGroups[str(ref)]
            except (KeyError, ValueError, TypeError):
                result["errors"].append("no action group '{}'".format(ref))
                continue
            ag_props = dict(ag.pluginProps)
            if ag_props.get("HomeKit_publishDevice", False):
                result["skipped"].append(ag.id)
                names["skipped"].append(ag.name)
                continue
            if room <= 0:
                result["errors"].append("'{}': bridge '{}' is full ({} accessories)".format(ag.name, bridge_dev.name, self.BRIDGE_ACCESSORY_LIMIT))
                continue
            try:
                ag_props["homekit-name"] = HKutils.cleanup_name_for_homekit(ag.name)
                ag_props["HomeKit_deviceSubtype"] = "Switch"
                ag_props["HomeKit_bridgeUniqueID"] = uid
                self._publish_identity(ag, ag_props)   ## published before: a new identity, as Save does
                ag_props["HomeKit_publishDevice"] = True
                ag.replacePluginPropsOnServer(indigo.Dict(self._prune_publish_props(ag_props, "Switch")))
                self.device_list.add(ag.id)
                result["published"].append(ag.id)
                names["published"].append(ag.name)
                room -= 1
            except Exception as exc:
                self.logger.debug("Publish Action Groups: '{}'".format(ag.name), exc_info=True)
                result["errors"].append("'{}': {}".format(ag.name, exc))

        self.logger.info("Publish Action Groups to '{}': published {}{}{}".format(
            bridge_dev.name, ", ".join(names["published"]) or "none",
            "; already published (left as they are): " + ", ".join(names["skipped"]) if names["skipped"] else "",
            "; not published: " + "; ".join(result["errors"]) if result["errors"] else ""))
        if result["published"]:
            if not self._restart_bridge(bridge_dev, self._bridge_for_uid(uid)[1], "for the newly published action groups"):
                self.logger.info("Publish Action Groups: bridge '{}' isn't running: they're added when it starts".format(bridge_dev.name))
        return result

    ### callbacks from device selection menus
    def action_triggerHomeKitDevice(self, action):
        try:
            if self.debug11:
                self.logger.debug(f"action Trigger HomeKit Device Called.  {action.props=}")
            if self.pluginStartingUp:
                self.logger.debug("Still starting up. Ignoring Trigger Currently")
                return

            type_device = action.props.get('type_device', '')
            deviceId = action.props.get('deviceId', "")

            if deviceId == "":
                self.logger.info("DeviceId incorrect.  Please check menu items")
                return

            if int(deviceId) not in self.device_list_internal_idonly:
                self.logger.info("Selected Device not in internal HomeKitLinkSiri database.  ? Selected device no longer active, enabled, or running")
                return

            checkindex = self._own_index(int(deviceId))

            if checkindex != None:
                homekit_name = self.device_list_internal[checkindex]["devicename"]
                if self.debug11:
                    self.logger.debug(f"CheckIndex has found device with result {checkindex=}")
                if type_device=="camera_doorbell":
                    self.logger.info(f"Activating Camera DoorBell Notification in Home App, for Home device {homekit_name}")
                    self._ring_doorbell(self.device_list_internal[checkindex]["accessory"])
                    return
                elif type_device=="camera_motion_true":
                    self.logger.info(f"Setting Motion to Detected with Home Camera, for Home device {homekit_name}")
                    self.device_list_internal[checkindex]["accessory"].char_motion_detected.set_value(1)
                    return
                elif type_device=="camera_motion_false":
                    self.logger.info(f"Setting Motion to False with Home Camera, for Home device {homekit_name}")
                    self.device_list_internal[checkindex]["accessory"].char_motion_detected.set_value(0)
                    return

            else:
                self.logger.info(f"Device not able to be found.  ? Not running successfully in Homekit Plugin.")
                return
        except:
            self.logger.exception(f"Caught Exception with Action Notification.")

    def _camera_control_refresh(self, control_dev):
        for camera_id in list(self._camera_controls.get(control_dev.id, ())):
            for item in self.device_list_internal:
                if item["deviceid"] == camera_id and item.get("accessory") is not None and getattr(item["accessory"], "control", None):
                    try:
                        HKCameraControl.update_from_device(item["accessory"], control_dev)
                    except Exception:
                        self.logger.debug("camera control refresh failed", exc_info=True)

    def talk_through_list(self, filter="", valuesDict=None, typeId="", targetId=0):
        """Where the Home app's talk can play: UniFi Protect camera speakers, AirPlay devices (Apple TV plugin)."""
        items = [(-1, "None (default)"), (-2, "%%separator%%")]
        try:
            cameras = HKDevicesCameraUniFi.talk_through_list()
        except Exception:
            self.logger.debug("talk through list", exc_info=True)
            cameras = []
        return items + (cameras or [(-3, "%%disabled:No UniFi Protect cameras or AirPlay devices found%%")])

    def camera_control_list(self, filter="", valuesDict=None, typeId="", targetId=0):
        """Devices with on/off (gate relays, locks, UniFi Access doors, lights) and action groups."""
        try:
            devices = sorted(((d.id, d.name) for d in indigo.devices if "onOffState" in d.states), key=lambda x: self._natural_key(x[1]))
            groups = sorted(((g.id, g.name) for g in indigo.actionGroups), key=lambda x: self._natural_key(x[1]))
            items = [(-1, "None (default)"), (-2, "%%separator%%"), (-3, "%%disabled:Devices:%%")]
            items.extend(devices)
            items.extend([(-4, "%%separator%%"), (-5, "%%disabled:Action groups:%%")])
            items.extend(groups)
            return items
        except Exception:
            self.logger.exception("camera control list")
            return [(-1, "None (default)")]

    def doorbell_list_generator(self, filter="", valuesDict=None, typeId="", targetId=0):  # (self, *args, **kwargs):
        """DoorBell Linked: camera doorbells first (a UniFi doorbell's own button), then on/off devices, each by name."""
        try:
            try:
                this_camera = int((valuesDict or {}).get("deviceId", 0) or 0)
            except (TypeError, ValueError):
                this_camera = 0
            camera_doorbells, onoff_devices = [], []
            for device in indigo.devices:
                if device.id == this_camera:
                    continue
                if HKDevicesCameraUniFi.is_unifi_camera(device) and HKDevicesCameraUniFi.is_doorbell(device):
                    model = HKDevicesCameraUniFi.camera_model(device)
                    camera_doorbells.append((device.id, f"{device.name}  (doorbell button{', ' + model if model else ''})"))
                elif "onOffState" in device.states:  # other doorbells: an on/off device
                    onoff_devices.append((device.id, device.name))
            camera_doorbells.sort(key=lambda x: x[1].lower())
            onoff_devices.sort(key=lambda x: x[1].lower())
            device_list = [(-1, "No DoorBell Device Selected")]
            if camera_doorbells:
                device_list.append((-3, "%%separator%%"))
                device_list.append((-2, "%%disabled:Camera doorbells (rings when its button is pressed):%%"))
                device_list.extend(camera_doorbells)
            device_list.append((-5, "%%separator%%"))
            device_list.append((-4, "%%disabled:On/off devices (rings when it turns on or off):%%"))
            device_list.extend(onoff_devices)
            return device_list
        except:
            self.logger.exception("Caught Exception DoorBell ")
            return [(-1, "No DoorBell Device Selected")]

    ########################################
    def debug_device_generator(self, filter="", valuesDict=None, typeId="", targetId=0):  # (self, *args, **kwargs):
        endpoint_list = []
        endpoint_list.append((-3, "No debug device"))
        for device_id in self.device_list:
            try:
                device = self.return_deviceorAG(device_id)
                device_props = dict(device.pluginProps)
                try:
                    deviceBridgeID = int(device_props.get("HomeKit_bridgeUniqueID", 99))
                except:
                    deviceBridgeID = 99
                ## no checks here - basically can select any device to debug - even those that are no active in Homekit.
                ## Even if not active will still be able to debug the DeviceUpdate state info.
                endpoint_list.append((int(device.id), device.name))  # tuple
            except:
                self.logger.exception("Exception in Show Devices")
        self.logger.debug("List:{}".format(endpoint_list))
        return sorted(endpoint_list)

    ## Bridge dialog "Select Type to List": which devices each entry lists. The lists keep the same three
    ## sections (available / on this bridge / on other bridges), sorted by name; "Plugin devices" and
    ## "Cameras (all)" also get grey sub-headers by plugin. The Search box narrows any list to matching names.
    SS_CAMERA_PLUGINS = {"org.cynic.indigo.securityspy": "Camera", "com.flyingdiver.indigoplugin.securityspy": "SecuritySpy Camera"}

    @staticmethod
    def _natural_key(name):
        """Case-insensitive, with numbers in order: 'apple' after 'Apple', 'Zone 2' before 'Zone 10'."""
        return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", str(name).lower())]

    def _is_bi_camera(self, dev):
        return dev.pluginId == "com.GlennNZ.indigoplugin.BlueIris" and dev.model == "BlueIris Camera"

    def _is_ss_camera(self, dev):
        return self.SS_CAMERA_PLUGINS.get(dev.pluginId) == dev.model

    def _listed_devices(self, list_type):
        """(device, sub-header or None) for a 'Select Type to List' entry. HomeKitLink's own bridges and
        HKSV Recorders are never listed (they can't be published); its Buttons devices are."""
        def publishable(dev):
            return not (dev.pluginId == self.pluginId and dev.deviceTypeId not in ("hkButtons", "hkSensor"))
        if list_type == "device":
            return [(d, None) for d in indigo.devices if publishable(d)]   ## no sub-headers: one sorted list is easiest to search
        if list_type == "plugin":
            names = {}
            out = []
            for d in indigo.devices:
                ## every device of a third-party plugin (any kind: relays, sensors, custom...), not Indigo's own
                ## interfaces (Z-Wave, Insteon... are com.perceptiveautomation.*) and not HomeKitLink's
                if d.pluginId and not d.pluginId.startswith("com.perceptiveautomation.") and d.pluginId != self.pluginId:
                    if d.pluginId not in names:
                        try:
                            plugin = indigo.server.getPlugin(d.pluginId)
                            name = plugin.pluginDisplayName if plugin.isInstalled() else ""
                        except Exception:
                            name = ""
                        names[d.pluginId] = name or "{} (not installed)".format(d.pluginId)
                    out.append((d, names[d.pluginId]))
            return out
        if list_type == "cameras":
            out = []
            for d in indigo.devices:
                if self._is_bi_camera(d):
                    out.append((d, "Blue Iris"))
                elif self._is_ss_camera(d):
                    out.append((d, "SecuritySpy"))
                elif HKDevicesCameraUniFi.is_unifi_camera(d):
                    out.append((d, "UniFi Protect"))
            return out
        rules = {
            "lights": lambda d: hasattr(d, "brightness"),
            "switch": lambda d: type(d) == indigo.RelayDevice,
            "sensor": lambda d: type(d) == indigo.SensorDevice,
            "thermostat": lambda d: type(d) == indigo.ThermostatDevice,
            "fan": lambda d: type(d) == indigo.SpeedControlDevice,
            "sprinkler": lambda d: type(d) == indigo.SprinklerDevice,
            "BI_camera": self._is_bi_camera,
            "SS_camera": self._is_ss_camera,
            "UP_camera": HKDevicesCameraUniFi.is_unifi_camera,
        }
        if list_type == "hk_buttons":   ## HomeKitLink's own publishable devices
            return [(d, None) for d in indigo.devices.iter("self") if d.deviceTypeId in ("hkButtons", "hkSensor")]
        rule = rules.get(list_type)
        return [(d, None) for d in indigo.devices if rule(d)] if rule else []

    def device_list_generator(self, filter="", valuesDict=None, typeId="", targetId=0):  # (self, *args, **kwargs):
        try:
            list_type = valuesDict.get("selectdevice_or_AG", "device")
            try:
                bridgeuniqueID = int(valuesDict.get("bridgeUniqueID", 99))
            except ValueError:
                bridgeuniqueID = 99
            if self.debug8:
                self.logger.debug("Device list Generator:\n valuesDict {} \n typeId {}".format(valuesDict, typeId))
            names = {"device": "Devices", "action_group": "Action Groups", "lights": "Lights", "switch": "Relays",
                     "sensor": "Sensors", "thermostat": "Thermostats", "fan": "Fans", "sprinkler": "Sprinklers",
                     "cameras": "Cameras", "BI_camera": "Blue Iris Cameras", "SS_camera": "Security Spy Cameras",
                     "UP_camera": "UniFi Protect Cameras", "hk_buttons": "HomeKitLink Buttons and Sensors", "plugin": "Plugin devices"}
            NametoUse = names.get(list_type, "Devices")
            bridge_names = {}
            for bridge in indigo.devices.iter("self.homeKitBridgeDevice"):
                try:
                    bridge_names[int(bridge.pluginProps.get("bridgeUniqueID", 0))] = bridge.name
                except (TypeError, ValueError):
                    pass

            if list_type == "action_group":
                items = [(ag, None) for ag in indigo.actionGroups]
            else:
                items = self._listed_devices(list_type)
            search = str(valuesDict.get("listSearch", "") or "").strip().lower()
            if search:   ## every word must appear in the name, in any order
                words = search.split()
                items = [(obj, header) for obj, header in items if all(w in obj.name.lower() for w in words)]
                NametoUse = '{} matching "{}"'.format(NametoUse, search)

            ## three sections, each: [(sub-header or None, id, label)]
            available, this_bridge, other_bridges = [], [], []
            for obj, header in items:
                if obj.id in self.device_list:
                    try:
                        bridgeassigned = int(obj.pluginProps.get("HomeKit_bridgeUniqueID", 99))  ## shouldnt ever =99
                    except (TypeError, ValueError):
                        bridgeassigned = 99
                    if bridgeassigned == bridgeuniqueID:  ## device assigned to this bridge can access
                        this_bridge.append((header, obj.id, obj.name))
                    else:  ## published by another bridge: shown, not selectable
                        where = bridge_names.get(bridgeassigned, "Bridge Id {}".format(bridgeassigned))
                        other_bridges.append((header, obj.id, "%%disabled:{}  (on {}):%%".format(obj.name, where), obj.name))
                else:
                    available.append((header, obj.id, obj.name))

            def section(entries, title, start_id):
                """Sorted entries under a grey title, with grey sub-headers when the list has them."""
                out = []
                if not entries:
                    return out, start_id
                out.append((start_id, "%%disabled:" + title + ":%%"))
                start_id -= 1
                entries.sort(key=lambda e: (self._natural_key(e[0] or ""), self._natural_key(e[-1])))
                current = object()
                for entry in entries:
                    header = entry[0]
                    if header is not None and header != current:
                        out.append((start_id, "%%disabled:   — " + header + " —%%"))
                        start_id -= 1
                        current = header
                    out.append((entry[1], entry[2]))
                out.append((start_id, "%%separator%%"))
                return out, start_id - 1

            device_list = []
            next_id = -1
            for entries, title in ((available, NametoUse + " available for publishing to HomeKit"),
                                   (this_bridge, NametoUse + " on this Bridge published to HomeKit"),
                                   (other_bridges, NametoUse + " on other Bridges published to HomeKit")):
                part, next_id = section(entries, title, next_id)
                device_list.extend(part)
            if not device_list:
                device_list.append((-1, "%%disabled:No " + NametoUse + " found in Indigo:%%"))
            return device_list
        except:
            self.logger.exception("")

        #
        # Detect a HomeKit type from an Indigo type
        # Based on Homekit brige - reasonable, quick starting point - a lot more work needed thought
        # regardless everything is user selectable - with advanced button - this should just be a guide
        # so no pivotal is completely right.
        #

    HEATER_COOLER_PLUGINS = ("com.GlennNZ.indigoplugin.ActronQUE",)   ## air conditioner plugins: Heater-Cooler by default

    def _default_subtype(self, deviceid, detecttype):
        """First subtype for the detected type - except cameras, which follow the camera's plugin,
        and air conditioners, which default to Heater-Cooler, and HomeKitLink Sensors, which use their kind."""
        try:
            dev = indigo.devices[deviceid]
            if dev.pluginId == self.pluginId and dev.deviceTypeId == "hkSensor" and self._mirror_kind(dev) and self._mirror_kind(dev)[0]:
                return self._mirror_kind(dev)[0]
        except Exception:
            pass
        if detecttype == "service_Thermostat":
            try:
                if indigo.devices[deviceid].pluginId in self.HEATER_COOLER_PLUGINS:
                    return "HeaterCooler"
            except Exception:
                pass
        if detecttype == "service_Camera":
            try:
                dev = indigo.devices[deviceid]
                if HKDevicesCameraUniFi.is_unifi_camera(dev):
                    return "UniFiProtectCamera"
                if dev.pluginId in ("org.cynic.indigo.securityspy", "com.flyingdiver.indigoplugin.securityspy"):
                    return "SecuritySpyCamera"
            except Exception:
                pass
        return self.homeKitSubTypes[detecttype][0]

    def detectHomeKitType(self, objId):
        try:
            if objId in indigo.actionGroups:
                return "service_Switch"

            dev = indigo.devices[objId]

            if dev.pluginId == self.pluginId and dev.deviceTypeId == "hkButtons":
                return "service_Buttons"
            if dev.pluginId == self.pluginId and dev.deviceTypeId == "hkSensor":
                kind = self._mirror_kind(dev)
                return (kind[1] if kind else "") or "service_TemperatureSensor"   ## Copy value only: any type with Show All

            if any(self._air_quality_guess(dev).values()):
                return "service_AirQuality"

            if dev.pluginId == "com.perceptiveautomation.indigoplugin.zwave" and dev.deviceTypeId == "zwLockType":
                return "service_LockMechanism"

            if dev.pluginId == "com.perceptiveautomation.indigoplugin.airfoilpro" and dev.deviceTypeId == "speaker":
                return "service_Speaker"

            if dev.pluginId == "com.pennypacker.indigoplugin.senseme":
                return "service_Fanv2"

            if dev.pluginId in ("com.boisypitre.vss","com.GlennNZ.indigoplugin.ParadoxAlarm","com.frightideas.indigoplugin.dscAlarm","com.berkinet.ad2usb", "net.papamac.indigoplugin.alarmdecoder-bridge"):
                return "service_Security"

            if dev.model == "BlindsT1234":
                return "service_WindowCovering"
            elif "Shutter" in dev.model:
                return "service_WindowCovering"

            if dev.pluginId == "com.fogbert.indigoplugin.fantasticwWeather":
                if dev.deviceTypeId == 'Weather': return "service_TemperatureSensor"
                if dev.deviceTypeId == 'Daily': return "service_HumiditySensor"

            if dev.pluginId == "com.GlennNZ.indigoplugin.BlueIris" or dev.pluginId == "org.cynic.indigo.securityspy" or dev.pluginId == "com.flyingdiver.indigoplugin.securityspy":
                return "service_Camera"
            if HKDevicesCameraUniFi.is_unifi_camera(dev):
                return "service_Camera"

            elif dev.displayStateImageSel == "TemperatureSensor":
                return "service_TemperatureSensor"

            elif "temperature" in dev.states:
                return "service_TemperatureSensor"

            elif dev.subModel == "Temperature":
                return "service_TemperatureSensor"

            elif dev.subModel == "Humidity":
                return "service_HumiditySensor"

            elif "brightnessLevel" in dev.states and "brightness" in dir(dev):
                if dev.supportsRGB:
                    return "service_Lightbulb"
                    ## not useful return "service_RGBLightbulb"
                else:
                    return "service_Lightbulb"

            elif "Outlet" in dev.model:
                return "service_Outlet"

            elif "speedIndex" in dir(dev):
                return "service_Fanv2"

            elif "sensorInputs" in dir(dev):
                if "protocol" in dir(dev) and str(dev.protocol) == "Insteon" and dev.model == "I/O-Linc Controller":
                    return "service_GarageDoorOpener"

                else:
                    return "service_GarageDoorOpener"

            elif "sensorValue" in dir(dev):
                if str(dev.protocol) == "Insteon" and "Motion Sensor" in dev.model:
                    return "service_MotionSensor"

                elif dev.pluginId == "com.perceptiveautomation.indigoplugin.zwave" and dev.deviceTypeId == "zwValueSensorType" and "LightSensor" in str(dev.displayStateImageSel):
                    return "service_LightSensor"

                elif "Leak" in dev.model:
                    return "service_LeakSensor"

                elif "Smoke" in dev.model:
                    return "service_SmokeSensor"

                elif "Humidity" in dev.model:
                    return "service_HumiditySensor"

                else:
                    return "service_MotionSensor"

            elif "supportsCoolSetpoint" in dir(dev):
                return "service_Thermostat"

            elif "zoneCount" in dir(dev):
                return "service_IrrigationSystem"

            else:
                # Fallback but only if there is an onstate, otherwise we return an unknown
                if "onState" in dir(dev):
                    return "service_Switch"
                else:
                    self.logger.warning(u"{} is defaulting to a HomeKit switch because the device type cannot be determined.  Select Use All to manually adjust with care".format(dev.name))
                    return "service_Switch"
                # return "Dummy"

        except Exception as e:
            self.logger.exception("Error in HomeKit device types")

    def subtype_generator(self, filter="", values_dict=None, *args, **kwargs):
        try:
            if self.debug8:
                self.logger.debug("subtype Generator/HomeKit Device Type. ValuesDict:{}".format(values_dict))

            showALL = values_dict.get("showALL", False)
            subtype_list = []
            if showALL:  ## return every subtype
                subtypestoReturn = list(self.homeKitSubTypes.values())
                flat_list_duplicates = [val for sublist in subtypestoReturn for val in sublist]
                subtypestoReturnnoDuplicates = []
                for value in flat_list_duplicates:
                    if value not in subtypestoReturnnoDuplicates:
                       subtypestoReturnnoDuplicates.append(value)
                #flat_list = [val for sublist in subtypestoReturnnoDuplicates for val in sublist]
                return subtypestoReturnnoDuplicates

            if "deviceId" in values_dict:
                if values_dict["deviceId"] != "":
                    if int(values_dict["deviceId"]) > 0:
                        device = self.return_deviceorAG(int(values_dict["deviceId"]))
                        selectedsubType = device.pluginProps.get("HomeKit_deviceSubtype", "")  # get user selected subtype.
                        published = device.pluginProps.get("HomeKit_publishDevice", False)  ## check if published if not - then can return all.
                        if selectedsubType != "" and published:
                            if self.debug8:
                                self.logger.debug("Subtype set by user, returning that. Rightly or Wrongly.")
                            return [selectedsubType]  ## TODO search list and present all options within list
                        detecttype = self.detectHomeKitType(int(values_dict["deviceId"]))
                        if self.debug8:
                            self.logger.debug("Detected Type:{}".format(detecttype))
                        if detecttype in self.homeKitSubTypes:
                            values_dict["deviceSubtype"] = self._default_subtype(int(values_dict["deviceId"]), detecttype)
                            return self.homeKitSubTypes[detecttype]
                        subtype_list.append(("invalid", "invalid device type"))
            else:
                subtype_list.append(("invalid", "invalid device type"))
            return subtype_list  # self.subTypesSupported
        except:
            self.logger.debug("Caught Exception subtypes:", exc_info=True)

    def devicestate_generator(self, filter="", values_dict=None, *args, **kwargs):
        try:
            state_list = []
            if "deviceId" in values_dict:
                try:
                    device = indigo.devices[int(values_dict["deviceId"])]
                    states = dict(device.states)
                    if len(states) > 0:
                        for key, value in states.items():
                            state_list.append((key, key + str(" == '" + str(value) + "'")))
                except:
                    state_list.append(("invalid", "invalid device type"))

            state_list.sort(key=lambda x: x[1])
            if self.debug8:
                self.logger.debug("Device State Generator List:\n{}".format(state_list))

        except TypeError:
            pass
            if self.debug8:
                self.logger.debug("type error skipped.")
        except:
            self.logger.debug("Caught Exception device State Generator", exc_info=True)
        return state_list

    def get_alt_name(self, device):
        homekit_name = device.pluginProps.get("homekit-name")
        if homekit_name:
            return homekit_name
        else:
            return ""

    #############################

    def _bridge_id_matches(self, stored_id, bridge_id):
        ## HomeKit_bridgeUniqueID may be stored as int or str depending on how it was saved
        try:
            return int(stored_id) == int(bridge_id)
        except (ValueError, TypeError):
            return False

    def return_deviceorAG(self, deviceorAGid):
        try:
            if (deviceorAGid in indigo.devices):
                deviceorAG = indigo.devices[deviceorAGid]
            else:
                deviceorAG = indigo.actionGroups[deviceorAGid]
            return deviceorAG
        except KeyError:
            self.logger.exception("Key Error:")
            return None

    ########################################
    def select_device(self, values_dict, type_id="", dev_id=None):
        self.logger.debug(u"select_device called")
        if self.debug8:
            self.logger.debug("Select Device Called and ValuesDict:\n{}".format(values_dict))
        errors_dict = indigo.Dict()
        deviceorAG = self.return_deviceorAG(int(values_dict["deviceId"]))
        try:
            device = deviceorAG
            values_dict["isDeviceSelected"] = True
            values_dict["HomeKit_publishDevice_2"] = device.pluginProps.get("HomeKit_publishDevice", False)
            values_dict["showSubtypes"] = True
            values_dict["deviceSensor"] = device.pluginProps.get("HomeKit_deviceSensor", "")  ## unless sensor device this isn't used. I believe. Hope.
            values_dict["doorbellId"] = str(device.pluginProps.get("HomeKit_doorbellId", "") or "-1")   ## none saved: the menu shows "No DoorBell", not blank
            values_dict["controlDevice"] = device.pluginProps.get("HomeKit_controlDevice", "") or "-1"
            values_dict["talkThrough"] = device.pluginProps.get("HomeKit_talkThrough", "") or "-1"
            values_dict["controlType"] = device.pluginProps.get("HomeKit_controlType", "") or "lock"
            values_dict["controlMode"] = device.pluginProps.get("HomeKit_controlMode", "") or "momentary"
            values_dict["controlSeconds"] = device.pluginProps.get("HomeKit_controlSeconds", "") or "3"
            values_dict["controlName"] = device.pluginProps.get("HomeKit_controlName", "")
            values_dict["tempSelector"] = device.pluginProps.get("HomeKit_tempSelector", False)
            values_dict["heatOnly"] = device.pluginProps.get("HomeKit_heatOnly", hasattr(device, "supportsCoolSetpoint") and not device.supportsCoolSetpoint)
            values_dict["noAuto"] = device.pluginProps.get("HomeKit_noAuto", False)
            values_dict["tempStep"] = device.pluginProps.get("HomeKit_tempStep", "default")
            values_dict["motionEnabled"] = device.pluginProps.get("HomeKit_motionEnabled", True)
            values_dict["inverseSelector"] = device.pluginProps.get("HomeKit_inverseSelector",False)
            values_dict["audioSelector"] = device.pluginProps.get("HomeKit_audioSelector", False)
            values_dict["unifiStreamURL"] = device.pluginProps.get("HomeKit_unifiStreamURL", "")
            values_dict["unifiTwoWay"] = device.pluginProps.get("HomeKit_unifiTwoWay", False)
            values_dict["unifiDoorbell"] = device.pluginProps.get("HomeKit_unifiDoorbell", False)
            values_dict["robotStart"] = device.pluginProps.get("HomeKit_robotStart", "") or "default"
            values_dict["robotStop"] = device.pluginProps.get("HomeKit_robotStop", "") or "default"
            values_dict["robotState"] = device.pluginProps.get("HomeKit_robotState", "") or "default"
            values_dict["robotRunning"] = device.pluginProps.get("HomeKit_robotRunning", "")
            guess = self._air_quality_guess(device) if not device.pluginProps.get("HomeKit_aqConfigured", False) else {}
            for field, _, _ in self.AQ_READINGS:
                values_dict[field] = device.pluginProps.get("HomeKit_" + field, "") or guess.get(field, "") or "none"
            values_dict["aqGasUnit"] = device.pluginProps.get("HomeKit_aqGasUnit", "") or "ugm3"
            zone_of = device.pluginProps.get("HomeKit_hcZoneOf", "")
            if not zone_of:   ## an Actron Que zone knows its main unit
                zone_of = str(getattr(device, "states", {}).get("deviceMasterController", "") or "")
            values_dict["hcZoneOf"] = zone_of or "none"

            ## auto select correct subtype
            detecttype = self.detectHomeKitType(int(values_dict["deviceId"]))
            if self.debug8:
                self.logger.debug("Detected Type:{}".format(detecttype))
            saved_subtype = device.pluginProps.get("HomeKit_deviceSubtype", "")
            if saved_subtype and device.pluginProps.get("HomeKit_publishDevice", False):
                values_dict["deviceSubtype"] = saved_subtype   ## the menu offers only the saved type for a published device
            elif detecttype in self.homeKitSubTypes:
                values_dict["deviceSubtype"] = self._default_subtype(int(values_dict["deviceId"]), detecttype)
            else:
                values_dict["deviceSubtype"] = saved_subtype

            alt_name = self.get_alt_name(device)
            values_dict["altName"] = alt_name if alt_name != device.name else ""
            self.camera_control_callback(values_dict)

        except KeyError:
            # No device is selected, so hide everything
            self._clear_device_selection(values_dict)
        return values_dict

    ########################################
    def toggle_publish(self, values_dict, type_id="", dev_id=None):
        self.logger.debug("toggle_publish called")
        if values_dict["isDeviceSelected"] and values_dict["HomeKit_publishDevice_2"]:
            values_dict["enablePublishFields"] = True
        else:
            values_dict["enablePublishFields"] = False
        return values_dict

    ########################################
    ## Publishing settings kept on a published device: these always, plus only its own type's (below).
    ## Anything else HomeKitLink once wrote there is removed on Save, and everything on unpublish.
    _CAMERAS = ("BlueIrisCamera", "SecuritySpyCamera", "UniFiProtectCamera")
    PUBLISH_KEYS_BY_TYPE = {
        "HomeKit_tempSelector": ("Thermostat", "TemperatureSensor", "HeaterCooler"),
        "HomeKit_inverseSelector": ("Blind", "Window", "Door", "GarageDoor"),
        "HomeKit_motionEnabled": _CAMERAS,
        "HomeKit_audioSelector": _CAMERAS,
        "HomeKit_doorbellId": _CAMERAS,
        "HomeKit_controlDevice": _CAMERAS,
        "HomeKit_talkThrough": _CAMERAS,
        "HomeKit_controlType": _CAMERAS,
        "HomeKit_controlMode": _CAMERAS,
        "HomeKit_controlSeconds": _CAMERAS,
        "HomeKit_controlName": _CAMERAS,
        "HomeKit_unifiStreamURL": ("UniFiProtectCamera",),
        "HomeKit_unifiTwoWay": ("UniFiProtectCamera",),
        "HomeKit_unifiDoorbell": ("UniFiProtectCamera",),
        "HomeKit_unifiStreamSize": ("UniFiProtectCamera",),
        "HomeKit_hcZoneOf": ("HeaterCooler",),
        "HomeKit_heatOnly": ("Thermostat",),
        "HomeKit_noAuto": ("Thermostat", "HeaterCooler"),
        "HomeKit_tempStep": ("Thermostat", "HeaterCooler"),
        "HomeKit_robotStart": ("Vacuum", "LawnMower"),
        "HomeKit_robotStop": ("Vacuum", "LawnMower"),
        "HomeKit_robotState": ("Vacuum", "LawnMower"),
        "HomeKit_robotRunning": ("Vacuum", "LawnMower"),
    }
    for _field in ("PM25", "PM10", "VOC", "NO2", "O3", "CO2", "AQI", "GasUnit", "Configured"):
        PUBLISH_KEYS_BY_TYPE["HomeKit_aq" + _field] = ("AirQualitySensor",)
    del _field

    @staticmethod
    def _is_publish_key(key):
        """A HomeKitLink publishing setting on a device (HomeKit_*, and the HomeKit name)."""
        return key.startswith("HomeKit_") or key == "homekit-name"

    @staticmethod
    def _unpublish_removes(key):
        """Settings an unpublish removes: all publishing settings except the AID generation, so publishing the device
        again doesn't bring back an AID its New HomeKit Identity replaced."""
        return Plugin._is_publish_key(key) and key != "HomeKit_aidGeneration"

    AID_GENERATION_MAX = 999   ## keeps an AID at 19 digits at most (HomeKit's AID is 64-bit)

    @staticmethod
    def _accessory_aid(bridgenumber, deviceid, generation=0):
        """A device's accessory ID (AID): its bridge number then its Indigo id, its generation between them when set."""
        return int(str(bridgenumber) + (str(generation) if generation > 0 else "") + str(deviceid))

    @staticmethod
    def _aid_generation(device):
        """A device's AID generation (a device, or its props)."""
        try:
            props = getattr(device, "pluginProps", device)
            return max(0, int(props.get("HomeKit_aidGeneration", 0) or 0))
        except Exception:
            return 0

    def _free_aid_generation(self, dev_id, uid, gen, driver=None):
        """The first generation from gen whose AID no other device on bridge uid has (AIDs are joined digits, so
        another device's AID could match), or None past AID_GENERATION_MAX."""
        uid = str(uid)
        in_use = set(getattr(getattr(driver, "accessory", None), "accessories", {}) or {})
        for other in indigo.devices:
            other_props = other.pluginProps
            if other.id != dev_id and other_props.get("HomeKit_publishDevice", False) \
                    and str(other_props.get("HomeKit_bridgeUniqueID", "")) == uid:
                in_use.add(self._accessory_aid(uid, other.id, self._aid_generation(other)))
        while gen <= self.AID_GENERATION_MAX:
            if self._accessory_aid(uid, dev_id, gen) not in in_use:
                return gen
            gen += 1
        return None

    def _unpublish_identity(self, props):
        """Unpublishing raises the AID generation, so a device published again is a new accessory to Home. With the
        same AID, Home (or a home hub with an old copy) matched it to its old record, and brought back what it kept,
        e.g. a camera's old control as No Response, and its recording not saved."""
        props["HomeKit_aidGeneration"] = min(self._aid_generation(props) + 1, self.AID_GENERATION_MAX)

    def _publish_identity(self, device, props):
        """A device published again (generation from an unpublish or New HomeKit Identity): skip a generation another
        device's AID has on its bridge, and start a camera's saved HKSV Home app settings again, as Home does."""
        gen = self._aid_generation(props)
        if gen <= 0:
            return   ## first published: its usual AID
        uid = str(props.get("HomeKit_bridgeUniqueID", ""))
        free = self._free_aid_generation(device.id, uid, gen, self._bridge_for_uid(uid)[1])
        if free is None:
            self.logger.warning(f"'{device.name}': no free HomeKit identity generation left on Bridge {uid}: it keeps generation {gen}")
            free = gen
        props["HomeKit_aidGeneration"] = free
        try:
            os.remove(self._hksv_state_path(device.id))
        except OSError:
            pass
        self.logger.info(f"'{device.name}': published again with a new HomeKit identity (accessory ID {self._accessory_aid(uid, device.id, free)}): "
                         f"Home adds it as a new accessory. Set its room, name and settings in the Home app")

    def _prune_publish_props(self, device_props, subtype):
        """Remove type-specific settings that don't belong to the device's HomeKit type (e.g. Vacuum settings
        left after changing a device to Switch). Keys not listed are left alone."""
        for key, types in self.PUBLISH_KEYS_BY_TYPE.items():
            if key in device_props and subtype not in types:
                del device_props[key]
        if device_props.get("HomeKit_deviceSensor", None) == "":   ## an empty state choice does nothing
            del device_props["HomeKit_deviceSensor"]
        return device_props

    def save(self, values_dict, type_id="", dev_id=None):
        errors_dict = indigo.Dict()
        if self.debug8:
            self.logger.debug("Save Selected: \nValueDict\n{}".format(values_dict))
            ## Use this to altern sensor selection.. eg. if showall off and no sensor - set to default.
        publication_change = False
        try:
            device = self.return_deviceorAG(int(values_dict["deviceId"]))  ## device or AG
            if device == None:
                self.logger.error("Error Saving this device.")
                return
            device_props = dict(device.pluginProps)
            old_props = dict(device_props)

            if values_dict["HomeKit_publishDevice_2"]:
                # Note the 2 here - in the Alexa plugin this field was the same in the device and in the pluginConfig XML
                # so when I refactored to a Device approach everything crapped out.  Was because the  Plugin Config XML device had publish_Device
                # as did the actual device selected!  Took forever to find out why!
                if values_dict["altName"] != "":
                    alternate_name = HKutils.cleanup_name_for_homekit(values_dict["altName"])
                    if device_props.get("homekit-name", "") != alternate_name:
                        device_props["homekit-name"] = alternate_name
                else:
                    ## Blank HomeKit Name
                    blankname = device.name
                    values_dict["altName"] = HKutils.cleanup_name_for_homekit(device.name)
                    if device_props.get("homekit-name", "") != blankname:
                        device_props["homekit-name"] = blankname
                if values_dict["deviceSubtype"] != "":
                    alternate_subtype = values_dict['deviceSubtype']
                    if device_props.get("HomeKit_deviceSubtype") != alternate_subtype:
                        device_props["HomeKit_deviceSubtype"] = alternate_subtype

                if values_dict["deviceSensor"] != "":
                    alternate_sensor = values_dict['deviceSensor']
                    if device_props.get("HomeKit_deviceSensor") != alternate_sensor:
                        device_props["HomeKit_deviceSensor"] = alternate_sensor
                else:
                    ## deviceSensor is blank set it appropriately
                    ## for temperature and Humidity, plus others..
                    ## only used for sensor types
                    ## can be user selected away from this default - but set default.
                    if values_dict["deviceSubtype"] != "":
                        subtype = values_dict["deviceSubtype"]
                        # TODO change to contains sensor in string - may add other problem...
                        if subtype in ("TemperatureSensor", "HumiditySensor", "OccupancySensor", "SmokeSensor", "ContactSensor", "CarbonDioxideSensor", "LightSensor", "LeakSensor", "CarbonMonoxideSensor"):
                            settoSensor = "sensorValue"
                            device_props["HomeKit_deviceSensor"] = settoSensor

                if values_dict["doorbellId"] != "":
                    alternate_sensor = values_dict['doorbellId']
                    if device_props.get("HomeKit_doorbellId") != alternate_sensor:
                        device_props["HomeKit_doorbellId"] = alternate_sensor

                if values_dict["bridgeUniqueID"] != "":
                    bridge_id = values_dict['bridgeUniqueID']
                    if device_props.get("HomeKit_bridgeUniqueID") != bridge_id:
                        device_props["HomeKit_bridgeUniqueID"] = bridge_id

                ## add motion Selector selector
                if values_dict["motionEnabled"] != "":
                    motionEnabled = values_dict['motionEnabled']
                    if device_props.get("HomeKit_motionEnabled") != motionEnabled:
                        device_props["HomeKit_motionEnabled"] = motionEnabled

                if values_dict["tempSelector"] != "":
                    tempSelector = values_dict['tempSelector']
                    if device_props.get("HomeKit_tempSelector") != tempSelector:
                        device_props["HomeKit_tempSelector"] = tempSelector

                if values_dict["inverseSelector"] != "":
                    inverseSelector = values_dict['inverseSelector']
                    if device_props.get("HomeKit_inverseSelector") != inverseSelector:
                        device_props["HomeKit_inverseSelector"] = inverseSelector

                if values_dict["audioSelector"] != "":
                    audioSelector = values_dict['audioSelector']
                    if device_props.get("HomeKit_audioSelector") != audioSelector:
                        device_props["HomeKit_audioSelector"] = audioSelector

                if values_dict.get("deviceSubtype") in self._CAMERAS:
                    device_props["HomeKit_controlDevice"] = str(values_dict.get("controlDevice", "-1") or "-1")
                    device_props["HomeKit_talkThrough"] = str(values_dict.get("talkThrough", "-1") or "-1")
                    device_props["HomeKit_controlType"] = str(values_dict.get("controlType", "lock") or "lock")
                    device_props["HomeKit_controlMode"] = str(values_dict.get("controlMode", "momentary") or "momentary")
                    device_props["HomeKit_controlSeconds"] = str(values_dict.get("controlSeconds", "3") or "3").strip()
                    device_props["HomeKit_controlName"] = str(values_dict.get("controlName", "") or "").strip()

                if values_dict.get("deviceSubtype") == "UniFiProtectCamera":
                    device_props["HomeKit_unifiStreamURL"] = str(values_dict.get("unifiStreamURL", "")).strip()
                    device_props["HomeKit_unifiTwoWay"] = bool(values_dict.get("unifiTwoWay", False))
                    device_props["HomeKit_unifiDoorbell"] = bool(values_dict.get("unifiDoorbell", False))

                if values_dict.get("deviceSubtype") == "AirQualitySensor":
                    for field, _, _ in self.AQ_READINGS:
                        device_props["HomeKit_" + field] = str(values_dict.get(field, "none") or "none")
                    device_props["HomeKit_aqGasUnit"] = str(values_dict.get("aqGasUnit", "ugm3") or "ugm3")
                    device_props["HomeKit_aqConfigured"] = True

                if values_dict.get("deviceSubtype") == "Thermostat":
                    device_props["HomeKit_heatOnly"] = bool(values_dict.get("heatOnly", False))

                if values_dict.get("deviceSubtype") in ("Thermostat", "HeaterCooler"):
                    device_props["HomeKit_noAuto"] = bool(values_dict.get("noAuto", False))
                    step = str(values_dict.get("tempStep", "default") or "default")
                    device_props["HomeKit_tempStep"] = step if step in HKutils.TEMP_STEPS and not device_props.get("HomeKit_tempSelector", False) else "default"

                if values_dict.get("deviceSubtype") == "HeaterCooler":
                    device_props["HomeKit_hcZoneOf"] = str(values_dict.get("hcZoneOf", "none") or "none")

                if values_dict.get("deviceSubtype") in ("Vacuum", "LawnMower"):
                    device_props["HomeKit_robotStart"] = str(values_dict.get("robotStart", "") or "")
                    device_props["HomeKit_robotStop"] = str(values_dict.get("robotStop", "") or "")
                    device_props["HomeKit_robotState"] = str(values_dict.get("robotState", "") or "")
                    device_props["HomeKit_robotRunning"] = str(values_dict.get("robotRunning", "") or "").strip()

                if not device_props.get("HomeKit_publishDevice", False):
                    publication_change = True
                    self._publish_identity(device, device_props)
                self.device_list.add(device.id)
                ## this is fine - will be added to internal_list on device start - just not removed from it
                ## internal_list is add only by start/stop.
                device_props["HomeKit_publishDevice"] = True
                values_dict["enablePublishFields"] = True
                if values_dict['deviceSubtype'] != device_props.get("HomeKit_deviceSubtype", None):
                    if device_props.get("HomeKit_deviceSubtype", None) != values_dict['deviceSubtype']:
                        device_props["HomeKit_deviceSubtype"] = values_dict['deviceSubtype']
            else:
                values_dict["enablePublishFields"] = False
                if device_props.get("HomeKit_publishDevice", False): publication_change = True
                recorder = self._hksv_recorder_for(device.id)
                if recorder is not None:
                    self.logger.warning("{}: unpublished, and removed from Home: Home deletes its recordings and turns its recording off. Its HomeKit Secure Video "
                                        "Recorder '{}' and its settings are kept. Published again, it's added to Home as a new camera: set its Recording Options "
                                        "again. To change a camera's settings, Save without unpublishing.".format(device.name, recorder.name))
                    ## The Recorder keeps the camera in HomeKit: keep its settings, so they're there if it's published again
                    device_props["HomeKit_publishDevice"] = False
                else:
                    ## Unpublished: no HomeKitLink settings are left on the device (every reader has a default), but its AID generation
                    device_props = {k: v for k, v in device_props.items() if not self._unpublish_removes(k)}
                if publication_change:   ## it was published: published again, it gets a new identity (see _publish_identity)
                    self._unpublish_identity(device_props)
                try:
                    self.device_list.discard(device.id)  ## not good to just remove here and internal list no longer deleted.
                    checkindex = self._own_index(device.id)   ## only its own entry: a camera may still use it as its doorbell
                    if checkindex != None:
                        self.logger.debug("Deleting item:{}".format(self.device_list_internal[checkindex]))
                        del self.device_list_internal[checkindex]
                        self._sync_internal_ids()
                    self.logger.info("Given just unpublished device to HomeKit, Bridge will need to be restarted for changes to take effect")
                except:
                    self.logger.debug("device_list remove error, Exception\n", exc_info=True)
            if device_props.get("HomeKit_publishDevice", False):
                self._prune_publish_props(device_props, device_props.get("HomeKit_deviceSubtype", ""))
            self.logger.debug(u"saving plugin props: \n{}".format(device_props))
            device.replacePluginPropsOnServer(indigo.Dict(device_props))

            if publication_change:
                if values_dict["enablePublishFields"]:
                    self.logger.warn("You have published a new device to HomeKit. ")
                    self.logger.warn("Once you press Save the Bridge will restart for this to take effect.")
                    self.logger.warn("Please feel free to continue to add devices meanwhile.")
                else:
                    self.logger.warn("You have removed a HomeKit Device.")
                    self.logger.warn("After pressing Save, the Bridge will restart for this to take effect.")
                    self.logger.warn("The device should disappear from HomeKit Clients in a short space of time.")
            elif device_props.get("HomeKit_publishDevice", False):   ## already published: say it saved, as the dialog doesn't
                changed = sorted(k.replace("HomeKit_", "") for k in set(old_props) | set(device_props)
                                 if self._is_publish_key(k) and old_props.get(k) != device_props.get(k))
                if changed:
                    self.logger.info(f"Saved '{device.name}': {', '.join(changed)} changed. Press Save to close the dialog, and the bridge restarts for this to take effect.")
                else:
                    self.logger.info(f"Saved '{device.name}': no changes.")

        except Exception as exc:
            self.logger.error(u"An unknown error occurred {}".format(str(exc)))
            self.logger.debug(u"uncaught exception: \n{}", exc_info=True)

        return values_dict, errors_dict

    ########################################
    # Menu Debug Items
    ########################################
    def show_internallist(self, *args, **kwargs):
        # Write all published devices to the event log with their friendly name
        self.logger.info(u"{0:=^165}".format(" self device_list_internal_idonly "))
        for device in self.device_list_internal_idonly:
            self.logger.info(f"{device}")
        self.logger.info(u"{0:=^165}".format(" self device_list_internal "))
        for device in self.device_list_internal:
            self.logger.info(f"{device}")
    ####

    def bridgeListGenerator(self, filter="", valuesDict=None, typeId="", targetId=0):
        """Every bridge ID a published device (or action group) uses, deleted bridges included, with its name and count."""
        counts = {}
        for obj in self._published_objects():
            try:
                uid = int(obj.pluginProps.get("HomeKit_bridgeUniqueID", 99))
            except (TypeError, ValueError):
                continue
            counts[uid] = counts.get(uid, 0) + 1
        counts.pop(99, None)
        myArray = []
        for uid in sorted(counts):
            bridge_dev = self._bridge_for_uid(uid)[0]
            name = f"'{bridge_dev.name}'" if bridge_dev is not None else "DELETED"
            myArray.append((uid, f"Bridge {uid}  {name}: {counts[uid]} published"))
        return myArray
    ########################################
    def menu_actionResetAccessories(self, valuesDict, typeId):
        self.logger.debug("Reset Bridge Accessories called.  valueDict {}".format(valuesDict))
        try:
            Bridgedevice = int(valuesDict["Bridge"])  ## deviceID not BridgeUniqueI
            Bridge = indigo.devices[Bridgedevice].pluginProps.get("bridgeUniqueID", 99)
            self.logger.debug("Using Path:{}".format(self.pluginprefDirectory))
            self.logger.info(f"Checking for busy_state file with UniqueID of {Bridge}")

            onlyfiles = [f for f in listdir(self.pluginprefDirectory) if isfile(join(self.pluginprefDirectory, f))]
            self.logger.debug("Found Files:{}".format(onlyfiles))

            for file in onlyfiles:
                if "busy_home" in file:
                    ## we have a suitable file
                    ## remove state
                    checknumber = file[10:]  ## remove .state
                    checknumber2 = checknumber[:-6]  ## get numbers go backwards to avoid error with smaller digits.  Also now 6 digits, so remove front and back
                    self.logger.debug("Should leave number only regardless of length of Unique ID {}".format(checknumber2))
                    if str(checknumber2) == str(Bridge):
                        ## make sure can manage old 4 digits to 9 digit numbers even thought it is only affecting me!
                        self.logger.warning(f"Found Bridge Security File {file} linked to Bridge ID {Bridge}  Deleting this file.".format(checknumber2))
                        if os.path.isfile(os.path.join(self.pluginprefDirectory, file)):
                            os.remove(os.path.join(self.pluginprefDirectory, file))
                            self.logger.warning("Deleted file {}".format(file))

            self.restartBridge()

        except:
            self.logger.exception("Caught Exception with this action")

    def menu_actionRefreshBridgeConfig(self, valuesDict, typeId):
        """Raise a running bridge's configuration number (c#): every Home device then fetches its accessories again
        and drops any no longer published. The bridge keeps its pairing and keeps running."""
        try:
            bridge_dev = indigo.devices[int(valuesDict["Bridge"])]
            uid = bridge_dev.pluginProps.get("bridgeUniqueID", "")
            driver = next((d for d in self.driver_multiple if d is not None and str(d.indigodeviceid) == str(uid)), None)
            if driver is None or getattr(driver, "loop", None) is None or not driver.loop.is_running():
                self.logger.warning(f"'{bridge_dev.name}' isn't running: start it, then try again")
                return
            def bump():
                driver.config_changed()   ## persists (atomically) and updates the mDNS advertisement
                self.logger.info(f"'{bridge_dev.name}' (Bridge {uid}): configuration number now {driver.state.config_version}. "
                                 f"Home hubs, iPhones and iPads fetch its accessories again over the next few minutes")
            driver.loop.call_soon_threadsafe(bump)
        except Exception:
            self.logger.exception("Couldn't raise the bridge's configuration number")

    def publishedDeviceListGenerator(self, filter="", valuesDict=None, typeId="", targetId=0):
        """Published Indigo devices, by name, with their bridge (and generation, when they have one)."""
        devices = []
        for dev in indigo.devices:
            props = dev.pluginProps
            if not props.get("HomeKit_publishDevice", False):
                continue
            gen = self._aid_generation(dev)
            devices.append((str(dev.id), "{}  (Bridge {}{})".format(dev.name, props.get("HomeKit_bridgeUniqueID", "?"),
                                                                  ", generation {}".format(gen) if gen else "")))
        return sorted(devices, key=lambda d: d[1].lower())

    def menu_actionNewIdentity(self, valuesDict, typeId):
        """Give a published device a new accessory ID (AID): raise its generation, so Home removes the old accessory, with
        whatever Home kept for it, and adds the device as a new one. Restarts only its bridge."""
        try:
            if not valuesDict.get("identityConfirm", False):
                self.logger.warning("New HomeKit Identity: tick the box to confirm first. Nothing was changed")
                return
            dev_id = int(valuesDict.get("identityDevice", 0) or 0)
            if dev_id not in indigo.devices:
                self.logger.warning("New HomeKit Identity: choose a device first. Nothing was changed")
                return
            device = indigo.devices[dev_id]
            props = dict(device.pluginProps)
            if not props.get("HomeKit_publishDevice", False):
                self.logger.warning(f"New HomeKit Identity: '{device.name}' isn't published. Nothing was changed")
                return
            uid = str(props.get("HomeKit_bridgeUniqueID", ""))
            bridge_dev, driver = self._bridge_for_uid(uid)
            if bridge_dev is None:
                self.logger.warning(f"New HomeKit Identity: '{device.name}' has no bridge (Bridge {uid}). Nothing was changed")
                return
            old_gen = self._aid_generation(device)
            old_aid = self._accessory_aid(uid, dev_id, old_gen)
            gen = self._free_aid_generation(dev_id, uid, old_gen + 1, driver)
            if gen is None:
                self.logger.error(f"New HomeKit Identity: '{device.name}' has no generation left (up to {self.AID_GENERATION_MAX}). Nothing was changed")
                return
            new_aid = self._accessory_aid(uid, dev_id, gen)
            props["HomeKit_aidGeneration"] = gen
            device.replacePluginPropsOnServer(indigo.Dict(props))
            hksv_file = self._hksv_state_path(dev_id)
            self.logger.warning(f"'{device.name}': new HomeKit identity, accessory ID {old_aid} → {new_aid} (generation {gen}). Home removes "
                                f"the old accessory and adds this one as new, in the bridge's room: set its room, name, automations"
                                f"{', Recording Options' if os.path.exists(hksv_file) else ''} and notifications again in the Home app")

            def restart(dev_id=dev_id, bridge_id=bridge_dev.id, was_enabled=bridge_dev.enabled):
                try:
                    if was_enabled:
                        t.sleep(2)   ## let the new generation reach the server first
                        indigo.device.enable(bridge_id, value=False)
                        t.sleep(4)
                    ## Home starts the new accessory with recording off and no format: start HKLS's saved HKSV settings
                    ## the same way. Removed while the bridge is stopped, so the old accessory can't save them again.
                    try:
                        os.remove(self._hksv_state_path(dev_id))
                        self.logger.info(f"'{indigo.devices[dev_id].name}': its saved HKSV Home app settings were cleared for its new identity")
                    except OSError:
                        pass
                    if was_enabled:
                        indigo.device.enable(bridge_id, value=True)
                    else:
                        self.logger.info(f"Bridge '{indigo.devices[bridge_id].name}' is disabled: the new identity takes effect when it's enabled")
                except Exception:
                    self.logger.exception("New HomeKit Identity: bridge restart failed")
            threading.Thread(target=restart, daemon=True, name="HKLS-new-identity").start()
            valuesDict["identityConfirm"] = False   ## a second press needs ticking again: each press is another new identity
            return valuesDict
        except Exception:
            self.logger.exception("New HomeKit Identity failed")

    def _published_on(self, uid):
        """Devices and action groups published in HomeKitLink to bridge uid."""
        return [o for o in self._published_objects() if self._bridge_id_matches(o.pluginProps.get("HomeKit_bridgeUniqueID", 99), uid)]

    def menu_actionMoveAccessories(self, valuesDict, typeId):
        """Move every device and action group published to one bridge (a deleted one too) onto another. Needs Confirm
        ticked: unticked, it logs how many would move."""
        try:
            try:
                toBridgedevice = int(valuesDict.get("toBridge", 0) or 0)   ## deviceID not BridgeUniqueID
                fromBridge = int(valuesDict.get("fromBridge", 99) or 99)   ## UniqueID, from bridgeListGenerator
                to_dev = indigo.devices[toBridgedevice]
                toBridge = int(to_dev.pluginProps.get("bridgeUniqueID", 99))
            except (KeyError, ValueError, TypeError):
                self.logger.warning("Move Accessories: choose the From and To bridges first. Nothing was moved")
                return
            if toBridge == 99 or fromBridge == 99:
                self.logger.warning("Move Accessories: choose the From and To bridges first. Nothing was moved")
                return
            if toBridge == fromBridge:
                self.logger.warning("Move Accessories: the From and To bridges are the same. Nothing was moved")
                return

            published = self._published_on(fromBridge)
            if not published:
                self.logger.info(f"Move Accessories: nothing is published to Bridge {fromBridge}. Nothing was moved")
                return valuesDict
            if not valuesDict.get("moveConfirm", False):
                self.logger.warning(f"Move Accessories: {len(published)} devices / action groups are published to Bridge {fromBridge}: "
                                    + ", ".join(sorted(o.name for o in published))
                                    + f". Tick Confirm to move them to '{to_dev.name}'. Nothing was moved")
                return valuesDict

            to_driver = self._bridge_for_uid(toBridge)[1]
            moved_ids = []   ## devices (not action groups) moved

            def move(obj, props):
                props["HomeKit_bridgeUniqueID"] = toBridge
                ## its accessory ID changes with the bridge number; skip a generation whose ID another device there has
                gen = self._aid_generation(props)
                free = self._free_aid_generation(obj.id, toBridge, gen, to_driver)
                if free is not None and free != gen:
                    props["HomeKit_aidGeneration"] = free
                obj.replacePluginPropsOnServer(indigo.Dict(props))
                self.logger.warning(f"Moved '{obj.name}' from Bridge {fromBridge} to '{to_dev.name}' ({toBridge}): "
                                    f"accessory ID {self._accessory_aid(toBridge, obj.id, self._aid_generation(props))}")
                if isinstance(obj, indigo.Device):
                    moved_ids.append(obj.id)

            for obj in published:
                try:
                    move(obj, dict(obj.pluginProps))
                except Exception:
                    self.logger.exception(f"Move Accessories: couldn't move '{obj.name}'")
            ## On the new bridge each device has a new accessory ID: Home adds it as a new accessory, so a camera's saved
            ## HKSV Home app settings start again, as for a device published again. The source bridge (when it still exists)
            ## is stopped first, so it drops them and can't save those settings again.
            source_dev = self._bridge_for_uid(fromBridge)[0]
            source_running = source_dev is not None and source_dev.enabled
            if source_running:
                indigo.device.enable(source_dev.id, value=False)
                self.sleep(2)
            for device_id in moved_ids:
                hksv_file = self._hksv_state_path(device_id)
                if os.path.exists(hksv_file) and self._hksv_recorder_for(device_id) is not None:
                    try:
                        os.remove(hksv_file)
                        self.logger.info(f"'{indigo.devices[device_id].name}': its saved HKSV Home app settings were cleared: set its Recording Options in the Home app")
                    except OSError:
                        pass

            self.logger.warning(f"Move Accessories: moved {len(published)} from Bridge {fromBridge} to '{to_dev.name}' ({toBridge})")
            if to_dev.enabled:
                self.logger.info("Now restarting destination Bridge." + (" Restarting the source Bridge too, without them." if source_running else ""))
                indigo.device.enable(toBridgedevice, value=False)
                self.sleep(1)
                indigo.device.enable(toBridgedevice, value=True)
            else:
                self.logger.warning(f"Destination Bridge '{to_dev.name}' is disabled: the moved devices start when it's enabled")
            if source_running:
                indigo.device.enable(source_dev.id, value=True)
            self.logger.info("Moved accessories are new accessories in the Home app (new accessory IDs): set their rooms, names, "
                             "automations and scenes again. If the old bridge was deleted, remove it from the Home app too")
            valuesDict["moveConfirm"] = False
            return valuesDict
        except Exception:
            self.logger.exception("Move Accessories failed")
    ########################################
    def show_drivers(self, *args, **kwargs):
        # Write all published devices to the event log with their friendly name
        self.logger.info(u"{0:=^165}".format(" Drivers "))
        for driver in self.driver_multiple:
            self.logger.info(u"{}".format(" Driver {} :".format(driver.indigodeviceid)))

    ########################################
    def show_selfdevicelist(self, *args, **kwargs):
        # Write all published devices to the event log with their friendly name
        self.logger.info(u"{0:=^165}".format(" Self Device List "))
        for driver in self.device_list:
            self.logger.info(u"{0:=^165}".format(" Item {} :".format(driver)))

    ########################################
    def show_threads(self, *args, **kwargs):
        # Write all published devices to the event log with their friendly name
        self.logger.info(u"{0:=^165}".format(" Threads "))
        self.logger.info('Number of Active Threads:' + str(threading.activeCount()))
        for thread in self.driverthread_multiple:
            self.logger.info(u"{0:=^165}".format(" Thread {} :".format(thread.name)))

    ########################################
    ########################################
    def show_bridges(self, *args, **kwargs):
        # Write all published devices to the event log with their friendly name
        self.logger.info(u"{0:=^165}".format(" Bridges "))
        for bridge in self.bridge_multiple:
            self.logger.info(" Bridge {} :".format(bridge.indigodeviceid))
            for accessories in bridge.accessories:
                self.logger.info(f" Accessory {accessories}")

    ########################################
    PUBLICATION_LINE = "  {0:<11} {1:<36} {2:<30} {3:<18} {4:<34} {5:>3}  {6:<20} {7}"

    def _published_object(self, obj_id):
        """The Indigo device or action group, or None when it no longer exists (no exception logged)."""
        for collection in (indigo.devices, indigo.actionGroups):
            try:
                return collection[int(obj_id)]
            except (KeyError, ValueError, TypeError):
                continue
        return None

    def _published_objects(self):
        """Every Indigo device and action group published to HomeKit, read from Indigo now (orphans included)."""
        for collection in (indigo.devices, indigo.actionGroups):
            for obj in collection:
                try:
                    if obj.pluginProps.get("HomeKit_publishDevice", False):
                        yield obj
                except Exception:
                    continue

    def _publication_info(self, obj):
        """A published device's (or action group's) bridge, names, type, details, generation and accessory ID."""
        props = dict(obj.pluginProps)
        try:
            uid = int(props.get("HomeKit_bridgeUniqueID", 99))
        except (TypeError, ValueError):
            uid = 99
        subtype = props.get("HomeKit_deviceSubtype", "") or ("Action Group" if isinstance(obj, indigo.ActionGroup) else "")
        details = []
        if "Sensor" in subtype and props.get("HomeKit_deviceSensor", ""):
            details.append(props["HomeKit_deviceSensor"])
        doorbell = str(props.get("HomeKit_doorbellId", "-1"))
        if doorbell not in ("-1", ""):
            bell = self._published_object(doorbell)
            details.append("Doorbell: " + (bell.name if bell is not None else f"missing ({doorbell})"))
        if isinstance(obj, indigo.Device):
            recorder = self._hksv_recorder_for(obj.id)
            if recorder is not None:
                details.append("HKSV: " + recorder.name + ("" if recorder.enabled else " (disabled)"))
        gen = self._aid_generation(props)
        return {"uid": uid, "id": obj.id, "name": obj.name or "", "homekit_name": props.get("homekit-name", "") or "", "type": subtype or "",
                "details": ", ".join(details), "gen": gen, "aid": self._accessory_aid(uid, obj.id, gen) if uid != 99 else None}

    def _publication_line(self, info, status=""):
        return self.PUBLICATION_LINE.format(info["id"], info["name"][:36], info["homekit_name"][:30], info["type"][:18],
                                            info["details"][:34], info["gen"] or "-", info["aid"] or "-", status)

    def _publication_header(self, status="In HomeKit"):
        return self.PUBLICATION_LINE.format("Indigo ID", "Indigo Name", "HomeKit Name", "Type", "Sensor / Doorbell / HKSV",
                                            "Gen", "Accessory ID", status)

    def _bridge_summary(self, uid):
        """(log level, one line on a bridge: name, state, port, configuration number, pairing, accessories) and its
        running accessory IDs."""
        bridge_dev, driver = self._bridge_for_uid(uid)
        if bridge_dev is None:
            return logging.ERROR, f"Bridge {uid}: MISSING, no bridge device has this ID (deleted): these devices are orphaned", set()
        name = f"Bridge '{bridge_dev.name}' ({uid})"
        if not bridge_dev.enabled:
            return logging.WARNING, f"{name}: disabled", set()
        if driver is None:
            return logging.WARNING, f"{name}: enabled but not running", set()
        aids = set(getattr(getattr(driver, "accessory", None), "accessories", {}) or {})
        try:
            state = driver.state
            return logging.INFO, (f"{name}: running, port {state.port}, configuration number {state.config_version}, "
                                  f"{'paired' if state.paired else 'NOT PAIRED'}, {len(aids)} accessories"), aids
        except Exception:
            return logging.INFO, f"{name}: running, {len(aids)} accessories", aids

    def show_device_publications(self, *args, **kwargs):
        """Log every published device and action group, by bridge, with its accessory ID (AID) and generation."""
        by_bridge = {}
        for obj in self._published_objects():
            try:
                info = self._publication_info(obj)
                by_bridge.setdefault(info["uid"], []).append(info)
            except Exception:
                self.logger.exception("Exception in Show Device Publications")

        self.logger.info(u"{0:=^190}".format(" Currently Published Devices / Action Groups "))
        total = renewed = not_running = 0
        for uid in sorted(by_bridge, key=lambda u: (u == 99, u)):
            infos = sorted(by_bridge[uid], key=lambda i: i["name"].lower())
            if uid == 99:
                level, summary, aids = logging.ERROR, "No bridge set: these devices are published to no bridge", set()
            else:
                level, summary, aids = self._bridge_summary(uid)
            self.logger.info("")
            self.logger.log(level, summary)
            if uid == 99:
                self.logger.error("  → Unlink any Orphaned Devices unpublishes them; then publish each again from a bridge's dialog")
            elif self._bridge_for_uid(uid)[0] is None:
                self.logger.error(f"  → Move Accessories to another Bridge (From Bridge {uid}) puts them on a bridge; "
                                  f"or Unlink any Orphaned Devices unpublishes them")
            self.logger.info(self._publication_header())
            for info in infos:
                total += 1
                renewed += 1 if info["gen"] else 0
                if info["aid"] in aids:
                    self.logger.info(self._publication_line(info, "yes"))
                else:
                    not_running += 1
                    self.logger.log(level if level != logging.INFO else logging.WARNING, self._publication_line(info, "no"))
        self.logger.info("")
        self.logger.info(f"{total} published on {len([u for u in by_bridge if u != 99])} bridges; {not_running} not in HomeKit now "
                         f"(bridge disabled, missing or not running, or the device not added); {renewed} with a new HomeKit identity "
                         f"(Gen: from unpublishing and publishing again, or New HomeKit Identity)")
        self.logger.info(u"{0:=^190}".format(" That's the end of Published Devices / Action Groups "))

    #######################################
    # Menu Items
    ########################################
    def delete_isolated_devices(self, *args, **kwargs):
        """Unpublish every device and action group whose bridge device no longer exists (or that has no bridge set).
        A disabled bridge's devices are kept."""
        listofallBridges = set()
        for device in indigo.devices.iter("self.homeKitBridgeDevice"):
            try:
                listofallBridges.add(int(device.pluginProps.get("bridgeUniqueID", 99)))
            except (TypeError, ValueError):
                continue
        isolated_device_found = False
        for obj in list(self._published_objects()):
            try:
                device_props = dict(obj.pluginProps)
                try:
                    deviceBridgeID = int(device_props.get("HomeKit_bridgeUniqueID", 99))
                except (TypeError, ValueError):
                    deviceBridgeID = 99   ## blank: published to no bridge
                if deviceBridgeID in listofallBridges:
                    continue
                isolated_device_found = True
                where = f"was published to Bridge {deviceBridgeID}, which doesn't exist" if deviceBridgeID != 99 else "was published to no bridge"
                self.logger.warning(f"Orphaned: '{obj.name}' (Indigo ID {obj.id}) {where}. Unpublished; its HomeKit name is kept")
                device_props["HomeKit_publishDevice"] = False
                device_props["HomeKit_bridgeUniqueID"] = ""
                device_props["HomeKit_deviceSubtype"] = ""
                device_props["HomeKit_deviceSensor"] = ""
                obj.replacePluginPropsOnServer(indigo.Dict(device_props))
                self.device_list.discard(obj.id)
            except Exception:
                self.logger.exception(f"Couldn't unlink orphaned '{getattr(obj, 'name', obj)}'")

        if not isolated_device_found:
            self.logger.info("No orphaned devices found to have HomeKit linkage removed.  Full list follows below.")

        self.update_deviceList()
        self.show_device_publications()

    def check_dependencies(self):
        current_directory = Path.cwd()
        parent_directory = current_directory.parent
        pip_path = f"/Library/Frameworks/Python.framework/Versions/{sys.version_info.major}.{sys.version_info.minor}/bin/pip{sys.version_info.major}.{sys.version_info.minor}"
        pip_executable = pip_path  # e.g., "/Library/Frameworks/Python.framework/Versions/3.11/bin/pip3.11"
        requirements_file = current_directory / "requirements.txt"

        self.logger.info(u"{0:=^190}".format(""))
        self.logger.info("🔍🔍🔍 Checking Library dependencies, downloading and/or compiling in a temp directory, without installing. 🔍🔍🔍")

        with tempfile.TemporaryDirectory() as temp_dir:
            try:
                result = subprocess.run([
                    pip_executable, 'install', '--upgrade', '-r', str(requirements_file),
                    '-t', str(temp_dir), '--disable-pip-version-check'
                ], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,encoding='utf-8', errors='replace')

                if result.returncode == 0:
                    self.logger.info("✅ All dependencies listed in 'requirements.txt' are available for installation.")
                    self.logger.info(f"📝 Output:\n{result.stdout}")
                    return True
                else:
                    self.logger.info("❌ Some dependencies could not be verified.")
                    self.logger.info(f"📝 Output:\n{result.stdout}")

                    return False
            except FileNotFoundError as e:
                self.logger.info(f"❌ File not found error: {e}")
                return False
            except Exception as e:
                self.logger.info(f"❌ An unexpected error occurred: {e}")
                return False

    def install_xcode_tools(self):
        # Proceed to check for Xcode Command Line Tools
        try:
            result = subprocess.run(
                ['xcode-select', '-p'],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
            developer_path = result.stdout.strip()
            if result.returncode == 0 and os.path.exists(developer_path):
                self.logger.info("✅ Xcode Command Line Tools are installed at: %s", developer_path)
                ##self.logger.info("✅ This means why have come to this point is not so simple and hopefully log message helps")
                ##self.logger.info("✅ Because of this will continue Plugin Startup")
                return True
            else:
                self.logger.info("❌ Xcode Command Line Tools are NOT installed.")
                self.logger.info("❌ This may cause issues with compiling library dependencies and plugin failure. Attempting to install...")
                try:
                    subprocess.run(['xcode-select', '--install'], check=True)
                    self.logger.info("✅ Initiated installation of Xcode Command Line Tools.")
                    self.logger.info("✅ Please complete Pop up dialog, Install and restart plugin once completed.")

                except Exception as e:
                    self.logger.info("❌ Failed to install Xcode Command Line Tools: %s", e)
                    self.logger.info("❌ Please run 'xcode-select --install' from a Terminal.")
                    self.logger.info("ℹ️ See Forum Post Xcode tools sticky for more options.")
                return False
        except Exception as e:
            self.logger.error("❌ Error checking Xcode Command Line Tools: %s", e)
            return False

    def logging_issues(self, *args, **kwargs):
        """Write diagnostic info to the event log for troubleshooting."""
        self.logger.debug("Log any issues called...")
        self.logger.info(u"{0:=^190}".format(""))
        self.logger.info(u"{0:=^190}".format(" Logging info follows "))
        self.logger.info(u"{0:=^190}".format(""))

        self.logger.info("{0:=^130}".format(" Initializing New Plugin Session "))
        self.logger.info("{0:<30} {1}".format("Plugin name:", self.pluginDisplayName))
        self.logger.info("{0:<30} {1}".format("Plugin version:", self.pluginVersion))
        self.logger.info("{0:<30} {1}".format("Plugin ID:", self.pluginId))
        self.logger.info("{0:<30} {1}".format("Plugin Path:", self.pluginPath))
        self.logger.info("{0:<30} {1}".format("Indigo version:", indigo.server.version))
        self.logger.info("{0:<30} {1}".format("Silicon version:", str(platform.machine())))

        self.logger.info("{0:<30} {1}".format("Python version:", sys.version.replace('\n', '')))
        self.logger.info("{0:<30} {1}".format("Python Directory:", sys.prefix.replace('\n', '')))
        self.logger.info(u"{0:<30} {1}".format("FFmpeg :", self.ffmpeg_command_line.replace('\n', '')))
        self.logger.info("")

        # ── Library Install Success Check ──
        # The pip install process creates a file ending with 'pip-install-log-success.txt'
        # in the Packages directory. The filename may be prefixed with a version or
        # timestamp (e.g. '2.0.1-pip-install-log-success.txt'), so we use a glob
        # pattern to find any matching file rather than looking for an exact name.
        self.logger.info("{0:=^130}".format(" Library Install Status: "))

        packages_dir = Path(os.path.normpath(os.path.join(self.pluginPath, "..", "Packages")))
        success_files = sorted(packages_dir.glob("*pip-install-log-success.txt"))

        if success_files:
            # Report all found success markers (normally just one)
            for success_file in success_files:
                self.logger.info("✅ Found library install success marker: %s", success_file.name)
                try:
                    content = success_file.read_text(encoding='utf-8')
                    self.logger.info("{0:=^130}".format(f" Contents of {success_file.name}: "))
                    self.logger.info("Contents:\n%s", content)
                except UnicodeDecodeError as ude:
                    self.logger.error("Unicode decoding error reading '%s': %s", success_file.name, ude)
                except Exception as e:
                    self.logger.error("Error reading '%s': %s", success_file.name, e)

            self.logger.info("✅ ✅ Confirmed Library Installs have been successfully Completed ✅ ✅")
        else:
            self.logger.info("❌ No file ending with 'pip-install-log-success.txt' found in: %s", packages_dir)
            self.logger.info("❌ This means required Python libraries have NOT been installed correctly.")
            self.logger.info("❌ The plugin may have encountered errors during pip install at startup.")
            self.logger.info("❌ Common causes:")
            self.logger.info("❌   1. Xcode Command Line Tools are not installed (needed to compile C extensions)")
            self.logger.info("❌   2. Network issues prevented downloading packages from PyPI")
            self.logger.info("❌   3. Insufficient disk space or file permission errors")
            self.logger.info("❌ Check the plugin log above for pip install error output.")
            self.logger.info("❌ You can also check for pip logs in: %s", packages_dir)

        self.logger.info(u"{0:=^190}".format(""))

        # ── Xcode Command Line Tools ──
        self.logger.info("{0:=^130}".format(" Xcode Command Line Tools Check: "))
        self.logger.info("✅ Xcode Command Line Tools are needed for compiling native dependencies. Checking...")
        self.install_xcode_tools()
        self.logger.info(u"{0:=^190}".format(""))

        self.check_dependencies()

        self.logger.info(u"{0:=^190}".format(""))
        # ── Advanced Settings ──
        self.logger.info("{0:=^130}".format(" Advanced Settings: "))
        self.logger.info(f"Selected IP version: {self.select_ip_version}")
        self.logger.info(f"Select interfaces: {self.select_interfaces}")
        self.logger.info(f"  default_listen_address:         {self.default_listen_address}")
        if self.select_ip_version == IPVersion.V6Only and not _HAS_IPV6:
            self.logger.info(
                "  ⚠ IPVersion.V6Only selected but this system does not appear to have IPv6 support! "
                "Consider switching to IPVersion.V4Only in Plugin Config → Advanced."
            )
        if self.select_ip_version == IPVersion.V4Only:
            self.logger.info(
                f"  ⚠ ip_version is {self.select_ip_version} Good.  The HAP server is IPv4-only. "
                "Selecting anything else means that IPv6 mDNS sockets are created but serve no purpose. "
                "IPVersion.V4Only is strongly recommended."
            )
        if self.select_ip_version != IPVersion.V4Only:
            self.logger.info(
                f"  ⚠ ip_version is {self.select_ip_version} but the HAP server is IPv4-only. "
                "IPv6 mDNS sockets are created but serve no purpose. "
                "IPVersion.V4Only is recommended."
            )

        self.logger.info(f"HKLS Advertised Ip address: {self.HAPAdvertised_ipaddress}")
        self.logger.info(f"HKLS Server Ipaddress: {self.HAPServeripaddress}")

        if self.HAPAdvertised_ipaddress is None and self.HAPServeripaddress is None:
            self.logger.info(
                "HKLS Advertised Ipaddress and HKLS Server Ipaddress are None, which is acceptable. The server will decide the best option.")
        else:
            self.logger.warning("[HKLS Advertised Ipaddress and/or HKLS Server Ipaddress are set. Default is None.]")

        if self.HAPAdvertised_ipaddress is not None or self.HAPServeripaddress is not None:
            self.logger.info(
                f"Using Advanced settings: HAP Server IP {self.HAPServeripaddress} "
                f"(if NONE will be calculated) with advertised interfaces of: {self.HAPAdvertised_ipaddress}"
            )
            if self.HAPServeripaddress is not None and self.HAPAdvertised_ipaddress is not None:
                if self.HAPServeripaddress not in self.HAPAdvertised_ipaddress:
                    self.logger.warning(
                        f"It would seem that your IP address running HomeKit ({self.HAPServeripaddress}) "
                        "is not in the advertised IP addresses. This will likely cause issues, "
                        f"I would suggest you add {self.HAPServeripaddress} to the list of advertised interfaces in advanced config."
                    )

        self.Menu_show_runningids()


    def delete_busy_home(self, *args, **kwargs):
        # Write all published devices to the event log with their friendly name
        listofstateids = []
        for device in indigo.devices.iter("self"):
            # if device.enabled:  ## enabled or disabled if exists want to save state file
            try:
                uniqueID = int(device.pluginProps.get("bridgeUniqueID", 99))
            except ValueError:
                uniqueID = 99
            if uniqueID != 99:
                listofstateids.append(str(uniqueID))
        self.logger.debug("Found devices with these matching IDs:{}".format(listofstateids))
        ## format file is busy_home_1232.state - check against the 1232 only
        self.logger.debug("Using Path:{}".format(self.pluginPath))
        onlyfiles = [f for f in listdir(self.pluginprefDirectory) if isfile(join(self.pluginprefDirectory, f))]

        self.logger.debug("Found Files:{}".format(onlyfiles))

        for file in onlyfiles:
            if "busy_home" in file:
                ## we have a suitable file
                ## remove state
                checknumber = file[10:]  ## remove .state
                checknumber2 = checknumber[:-6]  ## get numbers go backwards to avoid error with smaller digits.  Also now 6 digits, so remove front and back
                self.logger.debug("Should leave number only regardless of length of Unique ID {}".format(checknumber2))
                if len(checknumber2) >= 4:
                    ## make sure can manage old 4 digits to 9 digit numbers even thought it is only affecting me!
                    if str(checknumber2) not in listofstateids:
                        self.logger.warning("No HomeKitLink-Siri Bridge with an ID {}.  Must be orphaned.  Deleting this file.".format(checknumber2))
                        if os.path.isfile(os.path.join(self.pluginprefDirectory, file)):
                            os.remove(os.path.join(self.pluginprefDirectory, file))
                            self.logger.warning("Deleted file {}".format(file))
                    else:
                        self.logger.debug("HomeKitLink-Siri Bridge with unique ID {} exists.  Moving On.".format(checknumber2))

    def restartBridge(self, *args, **kwargs):
        self.logger.info("Restart all Bridges.")
        for device in indigo.devices.iter("self.homeKitBridgeDevice"):
            ## only turn on, turn off if device already on.
            if device.enabled:
                indigo.device.enable(device.id, value=False)
                self.sleep(4)
                indigo.device.enable(device.id, value=True)
            self.sleep(1)
        return

        # ## stop the homekit driver
        # for driver in self.driver_multiple:
        #     driver.stop()
        # for bridge in self.bridge_multiple:
        #     bridge.stop()
        # self.sleep(3)
        # for threads in self.driverthread_multiple:
        #     threads.join(timeout=5)
        #     if threads.is_alive():
        #         self.logger.debug("{} Thread is still alive. Timeout occurred. Killing.".format(threads.name))
        #         self.logger.info("Restarting Plugin as thread not behaving.")
        #         self.restartPlugin()
        #
        # self.logger.info("Completing full Bridge(s) Shutdown...")
        # self.sleep(2)
        # ## update all devices and start Bridge again.
        # self.driver_multiple = []
        # self.bridge_multiple = []
        # self.driverthread_multiple = []
        #
        # self.update_deviceList()
        # self.startBridge()
        ## probably don't need this is full restarting able to happen
        # self.driver.async_add_job(self.driver.config_changed())

    ########################################
    ##
    def restartPlugin(self):
        # indigo.server.log(u"restart Plugin Called.")
        plugin = indigo.server.getPlugin('com.GlennNZ.indigoplugin.HomeKitLink-Siri')
        plugin.restart()

    #######################################
    ## More Menu Items
    #######################################
    def Menu_dump_accessories(self, *args, **kwargs):
        self.logger.debug("Dump accessories called...")
        self.logger.info(u"{0:=^130}".format(" Accessories Follow "))
        for num in range(0, len(self.bridge_multiple)):
            self.logger.info("*** Next HomeKit Bridge ***")
            if self.debug6:
                self.logger.debug("{}".format(self.bridge_multiple[num].accessories))
            self.logger.info("{" + "\n".join("{!r}: {!r},".format(k, v) for k, v in self.bridge_multiple[num].accessories.items()) + "}")

    def Menu_show_runningids(self, *args, **kwargs):
        """Log the devices running in HomeKit, those on an enabled bridge yet not running, and any deleted from Indigo."""
        self.logger.debug("Show Running Ids called...")
        deleted_devices = []
        running, not_running = [], []
        for ids, infos in ((list(dict.fromkeys(self.running_deviceids)), running),
                           ([i for i in dict.fromkeys(self.device_list_internal_idonly) if i not in self.running_deviceids], not_running)):
            for obj_id in ids:
                try:
                    obj = self._published_object(obj_id)
                    if obj is None:
                        deleted_devices.append(obj_id)
                        continue
                    infos.append(self._publication_info(obj))
                except Exception:
                    self.logger.exception(f"Identify Devices Running: couldn't read device {obj_id}")
        known = set(self.running_deviceids) | set(self.device_list_internal_idonly)
        not_started = []
        for obj in self._published_objects():
            try:
                if obj.id not in known:
                    not_started.append(self._publication_info(obj))
            except Exception:
                self.logger.exception(f"Identify Devices Running: couldn't read '{obj.name}'")

        def log_section(title, infos, level):
            self.logger.info(u"{0:=^190}".format(title))
            self.logger.info("  {0:<8} ".format("Bridge") + self._publication_header("")[2:])
            for info in sorted(infos, key=lambda i: (i["uid"], i["name"].lower())):
                self.logger.log(level, "  {0:<8} ".format(info["uid"] if info["uid"] != 99 else "-") + self._publication_line(info, "")[2:])

        log_section(" Device Bridges enabled and up and Running ({}) ".format(len(running)), running, logging.INFO)
        if not_running:
            log_section(" Enabled Bridge, yet not Running Devices ({}) ".format(len(not_running)), not_running, logging.WARNING)
        if not_started:
            log_section(" Published, but its Bridge is Disabled, Deleted or not Set ({}) ".format(len(not_started)), not_started, logging.WARNING)
            self.logger.info("  Show Device Publications shows each bridge's state. A deleted bridge's devices: Move Accessories to "
                             "another Bridge, or Unlink any Orphaned Devices")
        if deleted_devices:
            self.logger.info(u"{0:=^190}".format(" No longer in Indigo yet registered in HomeKit "))
            for obj_id in deleted_devices:
                self.logger.warning(f"Indigo Device ID {obj_id}: Deleted but still in HomeKit.")
        self.logger.info(u"{0:=^190}".format(""))

    def Menu_Crash(self, *args, **kwargs):
        self.logger.debug("Crash Homekit Called... ..")

    def Menu_runffmpeg(self, *args, **kwargs):
        self.logger.debug("runffmpeg Called...")
        # democall = ['./ffmpeg/ffmpeg', '-rtsp_transport', 'tcp', '-probesize', '32', '-analyzeduration', '0', '-re', '-i', 'rtsp://test:DR7yhrheu5@192.168.1.208:801/Back1&stream=2&fps=15&kbps=299', '-map', '0:0', '-c:v', 'copy', '-preset', 'ultrafast', '-tune', 'zerolatency', '-pix_fmt', 'yuv420p', '-color_range', 'mpeg', '-f', 'rawvideo', '-r', '15', '-b:v', '299k', '-bufsize', '2392k', '-maxrate', '299k', '-payload_type', '99', '-ssrc', '3961695', '-f', 'rtp', '-srtp_out_suite', 'AES_CM_128_HMAC_SHA1_80', '-srtp_out_params', 'ztkVCV7ooxnJDDyucPR1pMwY9C38gkDd15OdxfLI', 'srtp://192.168.1.28:51243?rtcpport=51243&localrtcpport=51243&pkt_size=1316', '-map', '0:1?', '-vn', '-c:a', 'libfdk_aac', '-profile:a', 'aac_eld', '-flags', '+global_header', '-f', 'null', '-ac', '1', '-ar', '16k', '-b:a', '24k', '-bufsize', '96k', '-payload_type', '110', '-ssrc', '4265106', '-f', 'rtp', '-srtp_out_suite', 'AES_CM_128_HMAC_SHA1_80', '-srtp_out_params', 'R1IzVHfcmj5WQEaC4cw67HlAlXuilvkWD/ShsiJW', 'srtp://192.168.1.28:62585?rtcpport=62585&localrtcpport=62585&pkt_size=188']
        # self.ffmpeg_lastCommand = democall
        self.logger.info(u"{0:=^130}".format(" Run Ffmpeg Command "))
        self.logger.info("This will rerun the last ffmpeg video command so that output can be checked for errors and reviewed.")
        self.logger.info("If you haven't opened a stream it will be blank.  It may freeze and need plugin to be restarted....")
        self.logger.info("It will try for 15 seconds, any longer and something is up....")
        self.logger.info("Command List to run :")
        self.logger.info("{}".format(self.ffmpeg_lastCommand))
        if len(self.ffmpeg_lastCommand) == 0:
            self.logger.info("Seems like command empty ending.")
            return
        p1 = subprocess.Popen(self.ffmpeg_lastCommand, stderr=subprocess.PIPE, universal_newlines=True)
        try:
            outs, errs = p1.communicate(timeout=15)  # will raise error and kill any process that runs longer than 60 seconds
        except subprocess.TimeoutExpired as e:
            p1.kill()
            outs, errs = p1.communicate()
        self.logger.info("{}".format(outs))
        self.logger.warning("{}".format(errs))

        self.logger.info(u"{0:=^130}".format(" Run Ffmpeg Command Ended  "))
        self.logger.info(u"{0:=^130}".format(" Hopefully this provides some troubleshooting help  "))


    def Menu_runffprobe(self, *args, **kwargs):
        """Menu callback: probe all enabled camera streams with ffprobe and log codec compatibility."""
        self._run_ffprobe(debug_only=False)

    def Menu_hksv_readiness(self, *args, **kwargs):
        """Menu callback: for every published camera, which stream HKSV would record, copied or transcoded, and what
        that costs (a 10 s test recording each). In the background: a camera's streams take up to a minute."""
        lock = self.__dict__.setdefault("_hksv_readiness_lock", threading.Lock())
        if not lock.acquire(blocking=False):
            self.logger.info("HKSV readiness check is already running")
            return
        def run():
            try:
                self._hksv_readiness()
            except Exception:
                self.logger.exception("HKSV readiness check failed")
            finally:
                lock.release()
        threading.Thread(target=run, daemon=True, name="HKLS-hksv-readiness").start()

    def _hksv_readiness(self):
        import hksv_recorder as hr
        from homekitlink_ffmpeg import get_ffprobe_binary
        ffmpeg, ffprobe = get_ffmpeg_binary(), get_ffprobe_binary()
        cameras = [d for d in indigo.devices if d.pluginProps.get("HomeKit_publishDevice", False)
                   and d.pluginProps.get("HomeKit_deviceSubtype", "") in HKSV_CAMERA_SUBTYPES]
        if not cameras:
            self.logger.info("HKSV readiness: no published cameras")
            return
        self.logger.info("HKSV readiness: checking {} camera(s) in the background - each stream is read, then 10 s "
                         "is recorded as HKSV would (nothing is sent to HomeKit). Results follow when done.".format(len(cameras)))
        rows = []
        for n, dev in enumerate(cameras, 1):
            name = dev.name
            recorder_dev = self._hksv_recorder_for(dev.id)
            hk = self.hksv_by_camera.get(dev.id)
            rec = getattr(hk, "recorder", None)
            opts = self._hksv_options(recorder_dev) if recorder_dev else {"allow_copy": True, "encoder": "h264_videotoolbox"}
            selected = getattr(hk, "selected", None) or hr.TYPICAL_SELECTED
            row = {"name": name, "recorder": ("yes" if recorder_dev.enabled else "disabled") if recorder_dev else "none",
                   "stream": "", "mode": "", "cpu": None, "mem": None, "note": ""}
            rows.append(row)
            if rec is not None and rec.prebuffer is not None and rec.probes is not None:
                ## Already recording: its own stream check and its ffmpeg's measured use
                idx, mode, reason = rec.choice
                row.update(stream=rec.sources[idx][0] if idx is not None else "", mode=mode or "",
                           cpu=rec.cpu, mem=rec.mem_mb, note="running now - " + reason)
                continue
            config = self.get_CameraOptions(dev.id)
            if not config:
                row["note"] = "no camera settings (see log)"
                continue
            sources = hr.candidate_sources(config)
            if not sources:
                row["note"] = "no stream URL found"
                continue
            self.logger.info("HKSV readiness: {} ({}/{}) - checking {} stream(s)".format(name, n, len(cameras), len(sources)))
            if rec is not None and rec.probes is not None:   ## its Recorder has checked them already
                sources, probes = rec.sources, rec.probes
            else:
                probes = [hr.probe_stream(ffprobe, url) for _, url in sources]
            max_kbps = hr.copy_kbps_limit(selected)
            for (label, _), p in zip(sources, probes):
                self.logger.info("    " + hr.describe_probe(label, p, max_kbps))
            idx, mode, reason = hr.choose_source(sources, probes, selected, opts["allow_copy"])
            if idx is None:
                row["note"] = reason
                continue
            relabel = hr.copy_relabels(probes[idx]) if mode == "copy" else {}
            cmd = hr.build_command(ffmpeg, sources[idx][1], mode, selected, bool(probes[idx].get("audio_codec")),
                                   opts["encoder"], relabel)
            cost = hr.measure_cost(cmd)
            row.update(stream=sources[idx][0], mode=mode, note=reason)
            if "error" in cost:
                row["note"] = "test recording failed: " + cost["error"]
            else:
                row.update(cpu=cost["cpu"], mem=cost["mem_mb"])
        v = hr.TYPICAL_SELECTED["video"]
        self.logger.info("=" * 100)
        self.logger.info("HKSV readiness - one HKSV Recorder per camera: CPU is % of one core, measured on this Mac "
                         "({} cores, so {}% is all of them)".format(os.cpu_count(), (os.cpu_count() or 1) * 100))
        self.logger.info("Format: the hub's choice when it has made one, else the usual {}x{}@{} {} kbps".format(
            v["width"], v["height"], v["fps"], v["bitrate_kbps"]))
        self.logger.info("{:<28} {:<9} {:<26} {:<10} {:>7} {:>8}  {}".format("Camera", "Recorder", "Stream recorded", "Mode", "CPU %", "Mem MB", "Why"))
        self.logger.info("-" * 100)
        for r in rows:
            self.logger.info("{:<28} {:<9} {:<26} {:<10} {:>7} {:>8}  {}".format(
                r["name"][:28], r["recorder"], r["stream"][:26], r["mode"] or "-",
                "-" if r["cpu"] is None else r["cpu"], "-" if r["mem"] is None else r["mem"], r["note"]))
        total_cpu = sum(r["cpu"] or 0 for r in rows)
        total_mem = sum(r["mem"] or 0 for r in rows)
        self.logger.info("-" * 100)
        self.logger.info("All cameras recording: about {:.0f}% CPU ({:.1f} cores) and {:.0f} MB, running all the time "
                         "(HKSV keeps a prebuffer going while recording is allowed)".format(total_cpu, total_cpu / 100, total_mem))
        self.logger.info("Copy uses almost no CPU. Transcoding with VideoToolbox puts the encode on the Mac's hardware "
                         "encoder; the CPU shown is mostly decoding the camera's stream.")
        self.logger.info("=" * 100)

    def _add_enabled_camera(self, cameraoptions):
        """Add a camera to listofenabledcameras, replacing its entry from an earlier start of its bridge. Its stream
        check results carry over while its stream is the same: a restarted bridge (or a camera published again) used
        to add every camera again, unchecked, so all of them were checked again one by one and live view re-encoded
        until its turn came (15 minutes on a bridge of cameras)."""
        key = next((k for k in ("BI_name", "SS_name", "UP_name") if k in cameraoptions), None)
        if key is not None:
            for old in [cam for cam in self.listofenabledcameras if cam.get(key) == cameraoptions[key]]:
                if old.get("stream_source") == cameraoptions.get("stream_source"):
                    for k, v in old.items():
                        if k.startswith("ffprobe") and k not in cameraoptions:
                            cameraoptions[k] = v
                self.listofenabledcameras.remove(old)
        self.listofenabledcameras.append(cameraoptions)

    def _probe_cameras_background(self):
        """Probe, in the background, every published camera that hasn't been probed yet (no "ffprobe_video" key).
        Runs once startup has finished, and again whenever a bridge starts later: cameras on a bridge that started
        after a probe began used to be missed, and then had no stream data and no remote stream (remote viewing
        copied the full stream, which can't fit a 5G request)."""
        lock = self.__dict__.setdefault("_probe_lock", threading.Lock())
        if not lock.acquire(blocking=False):
            self._probe_again = True   ## a probe is running: it checks for new cameras again when it's done
            return
        try:
            while self.pluginStartingUp:
                t.sleep(1)
            while True:
                self._probe_again = False
                if any("ffprobe_video" not in cam for cam in list(self.listofenabledcameras)):
                    self._run_ffprobe(debug_only=True, only_new=True)
                if not self._probe_again:
                    break
        except Exception:
            self.logger.debug("Background camera probe failed", exc_info=True)
        finally:
            lock.release()

    def _run_ffprobe(self, debug_only=False, only_new=False):
        """Probe all enabled camera streams with ffprobe and log codec compatibility.
        only_new: only cameras not probed yet.

        :param debug_only: If True, all output uses debug level logging except one
            info summary line. If False, uses info level for results.
        """
        import json
        import subprocess

        log = self.logger.debug if debug_only else self.logger.info

        try:
            from homekitlink_ffmpeg import get_ffprobe_binary
            ffprobe_bin = get_ffprobe_binary()
        except Exception:
            self.logger.error("Could not locate ffprobe binary. Is homekitlink_ffmpeg installed and up to date?")
            return

        if debug_only:
            self.logger.info("Checking camera streams in background for HomeKit compatibility (see 'Check Camera Stream Compatibility' menu item for full output)")
        else:
            log("=" * 100)
            log("Camera Stream Compatibility Check")
            log("=" * 100)

        probe_list = list(self.listofenabledcameras)  ## a UniFi camera may be added again to probe its Medium stream
        if only_new:
            probe_list = [cam for cam in probe_list if "ffprobe_video" not in cam]
        for cam in probe_list:
            stream_source = cam.get("stream_source", "")
            cam_name = cam.get("cameraName", cam.get("BI_name", cam.get("SS_name", "Unknown")))
            video_codec_cfg = cam.get("video_codec", "libx264")
            audio_codec_cfg = cam.get("audio_codec", "libopus")
            support_audio = cam.get("support_audio", False)

            # Reset probe results for this camera
            cam["ffprobe_ok"] = False
            cam["ffprobe_video"] = None
            cam["ffprobe_audio"] = None

            if not stream_source:
                log("[%s] No stream_source configured — skipping.", cam_name)
                continue

            if not debug_only:
                log("-" * 80)
            log("[%s] Probing: %s", cam_name, HKDevicesCameraUniFi.mask_url(stream_source) if "UP_name" in cam else stream_source)

            # --- Stream info probe ---
            cmd = [
                ffprobe_bin,
                "-rtsp_transport", "tcp",
                "-v", "error",
                "-show_entries", "stream=index,codec_name,codec_type,width,height,r_frame_rate,pix_fmt,profile,level,sample_rate,channels,channel_layout",
                "-of", "json",
                "-i", stream_source,
            ]

            try:
                result = subprocess.run(cmd, capture_output=True, timeout=15)
            except subprocess.TimeoutExpired:
                self.logger.error("[%s] ffprobe timed out after 15 seconds.", cam_name)
                continue
            except Exception:
                self.logger.exception("[%s] Failed to run ffprobe.", cam_name)
                continue

            if result.returncode != 0:
                err_text = result.stderr.decode(errors="replace").strip() if result.stderr else "(no output)"
                if "UP_name" in cam:
                    err_text = HKDevicesCameraUniFi.mask_url(err_text)
                self.logger.error("[%s] ffprobe exited with code %d: %s", cam_name, result.returncode, err_text)
                continue

            try:
                probe = json.loads(result.stdout.decode(errors="replace"))
            except json.JSONDecodeError:
                self.logger.error("[%s] ffprobe returned invalid JSON.", cam_name)
                continue

            streams = probe.get("streams", [])
            if not streams:
                log("[%s] No streams found in source.", cam_name)
                continue

            cam["ffprobe_ok"] = True
            video_stream = None
            audio_stream = None
            for s in streams:
                if s.get("codec_type") == "video" and video_stream is None:
                    video_stream = s
                elif s.get("codec_type") == "audio" and audio_stream is None:
                    audio_stream = s

            # --- Frame rate (needed by GOP detection below) ---
            v_fps = 0.0
            if video_stream:
                v_fps_raw = video_stream.get("r_frame_rate", "0/1")
                try:
                    num, den = v_fps_raw.split("/")
                    v_fps = round(int(num) / int(den), 1) if int(den) else 0.0
                except Exception:
                    v_fps = 0.0

            # --- GOP detection (read a few seconds of frames) ---
            gop_frames = None
            gop_seconds = None
            if video_stream:
                gop_cmd = [
                    ffprobe_bin,
                    "-rtsp_transport", "tcp",
                    "-v", "error",
                    "-select_streams", "v:0",
                    "-show_entries", "packet=flags,pts_time,dts_time",
                    "-of", "csv=p=0",
                    "-read_intervals", "%+5",
                    "-i", stream_source,
                ]
                try:
                    gop_result = subprocess.run(gop_cmd, capture_output=True, timeout=15)
                    stdout_text = gop_result.stdout.decode(errors="replace").strip()
                    if gop_result.returncode == 0 and stdout_text:
                        lines = stdout_text.splitlines()
                        keyframe_indices = []
                        keyframe_times = []
                        for i, line in enumerate(lines):
                            parts = [p.strip() for p in line.split(",")]
                            # CSV order from ffprobe: pts_time, dts_time, flags
                            # Find which part contains the flags (has K or _)
                            flags = ""
                            time_val = None
                            for p in parts:
                                if "K" in p or p.startswith("_"):
                                    flags = p
                                else:
                                    if time_val is None and p != "N/A":
                                        try:
                                            time_val = float(p)
                                        except (ValueError, TypeError):
                                            pass

                            if "K" in flags:
                                keyframe_indices.append(i)
                                if time_val is not None:
                                    keyframe_times.append(time_val)

                        if len(keyframe_indices) >= 2:
                            gop_frames = keyframe_indices[1] - keyframe_indices[0]
                            if len(keyframe_times) >= 2:
                                gop_seconds = round(keyframe_times[1] - keyframe_times[0], 1)
                            elif v_fps and v_fps > 0:
                                gop_seconds = round(gop_frames / v_fps, 1)
                        elif len(keyframe_indices) == 1 and len(lines) > 1:
                            gop_frames = len(lines)
                            if v_fps and v_fps > 0:
                                gop_seconds = round(len(lines) / v_fps, 1)
                except subprocess.TimeoutExpired:
                    self.logger.debug("[%s] GOP probe timed out — skipping GOP detection.", cam_name)
                except Exception:
                    self.logger.debug("[%s] GOP probe failed — skipping GOP detection.", cam_name, exc_info=True)

            # --- Video analysis ---
            if video_stream:
                v_codec = video_stream.get("codec_name", "unknown")
                v_width = video_stream.get("width", 0)
                v_height = video_stream.get("height", 0)
                v_profile = video_stream.get("profile", "unknown")
                v_pix_fmt = video_stream.get("pix_fmt", "unknown")

                v_can_copy = v_codec == "h264"
                v_pix_ok = v_pix_fmt == "yuv420p"
                v_level = video_stream.get("level", -99)
                v_level_ok = 0 < v_level <= 40
                v_profile_ok = v_profile not in ("High 10", "High 4:2:2", "High 4:4:4 Predictive")
                v_res_ok = v_width > 0 and v_height > 0 and v_width % 2 == 0 and v_height % 2 == 0

                # GOP check — warn if too large for HomeKit (>4s is problematic)
                v_gop_ok = True
                if gop_seconds is not None and gop_seconds > 5.0:
                    v_gop_ok = False
                elif gop_frames is not None and gop_seconds is None and v_fps > 0:
                    estimated_secs = gop_frames / v_fps
                    if estimated_secs > 5.0:
                        v_gop_ok = False

                v_copy_safe = v_can_copy and v_pix_ok and v_profile_ok and v_res_ok

                cam["ffprobe_video"] = {
                    "codec": v_codec,
                    "width": v_width,
                    "height": v_height,
                    "fps": v_fps,
                    "profile": v_profile,
                    "level": v_level,
                    "pix_fmt": v_pix_fmt,
                    "copy_safe": v_copy_safe,
                    "gop_frames": gop_frames,
                    "gop_seconds": gop_seconds,
                    "gop_ok": v_gop_ok,
                    "level_ok": v_level_ok,
                    "profile_ok": v_profile_ok,
                    "pix_ok": v_pix_ok,
                    "res_ok": v_res_ok,
                    "action": "copy" if (v_copy_safe and video_codec_cfg == "copy") else "transcode",
                }

                self.logger.debug("[%s]   ffprobe_video: %s", cam_name, cam["ffprobe_video"])

                log("[%s]   Video: codec=%s  profile=%s  pix_fmt=%s  %sx%s @ %s fps",
                    cam_name, v_codec, v_profile, v_pix_fmt, v_width, v_height, v_fps)

                # GOP reporting
                if gop_frames is not None:
                    if gop_seconds is not None:
                        log("[%s]   GOP: %d frames (%.1fs between keyframes)", cam_name, gop_frames, gop_seconds)
                    else:
                        log("[%s]   GOP: %d+ frames (only 1 keyframe in ~5s sample)", cam_name, gop_frames)
                    if not v_gop_ok:
                        log(
                            "[%s]   ⚠ GOP is very large (%s). HomeKit needs frequent keyframes (every 2-4s). "
                            "Stream may take a long time to start or fail entirely. "
                            "Reduce the GOP/keyframe interval in your camera or NVR encoder settings.",
                            cam_name,
                            f"{gop_seconds:.1f}s" if gop_seconds else f"{gop_frames}+ frames",
                        )
                else:
                    log("[%s]   GOP: could not determine (no keyframes found in sample)", cam_name)

                if v_copy_safe:
                    log( "[%s]   ✓ H.264 + yuv420p — safe for copy/passthrough.", cam_name)
                elif not v_can_copy:
                    log("[%s]   ✗ Source is %s — must transcode.", cam_name, v_codec)
                log(f"[%s]   Level={v_level} (HomeKit advertises best ≤4.0) ", cam_name)
                if v_can_copy and not v_copy_safe:
                    reasons = []
                    if not v_pix_ok:
                        reasons.append(f"pix_fmt={v_pix_fmt} (need yuv420p)")

                    if not v_profile_ok:
                        reasons.append(f"profile={v_profile} (unsupported by HomeKit)")
                    if not v_res_ok:
                        reasons.append(f"resolution={v_width}x{v_height} (odd or zero)")
                    log("[%s]   ⚠ H.264 but not copy-safe: %s", cam_name, ", ".join(reasons))
                if v_copy_safe and video_codec_cfg == "copy":
                    log("[%s]   Config: video_codec=copy — passthrough active. Good.", cam_name)
                elif v_copy_safe and video_codec_cfg != "copy":
                    log("[%s]   Config: video_codec=%s — transcoding unnecessarily.", cam_name, video_codec_cfg)
                else:
                    log("[%s]   Config: video_codec=%s — transcode required.", cam_name, video_codec_cfg)
            else:
                log("[%s]   No video stream found!", cam_name)

            # --- Audio analysis ---
            if support_audio:
                if audio_stream:
                    a_codec = audio_stream.get("codec_name", "unknown")
                    a_rate = audio_stream.get("sample_rate", "0")
                    a_channels = audio_stream.get("channels", 0)

                    try:
                        a_rate_int = int(a_rate)
                    except (ValueError, TypeError):
                        a_rate_int = 0

                    cam["ffprobe_audio"] = {
                        "codec": a_codec,
                        "sample_rate": a_rate_int,
                        "channels": a_channels,
                        "action": "transcode",
                    }

                    log("[%s]   Audio: codec=%s  rate=%s  channels=%s",
                        cam_name, a_codec, a_rate_int, a_channels)
                    log("[%s]   Config encoder: %s — will transcode from %s.",
                        cam_name, audio_codec_cfg, a_codec)
                    if a_channels > 1:
                        log("[%s]   ℹ Source has %d channels — ffmpeg will downmix to mono for HomeKit.",
                            cam_name, a_channels)
                else:
                    cam["ffprobe_audio"] = {"present": False}
                    log("[%s]   Audio ENABLED but NO audio stream found in source!", cam_name)
                    log("[%s]   This will cause 'Output file does not contain any stream' errors.", cam_name)
                    log("[%s]   Consider disabling audio for this camera.", cam_name)
            else:
                has_audio = audio_stream is not None
                if has_audio:
                    a_codec = audio_stream.get("codec_name", "unknown")
                    cam["ffprobe_audio"] = {"codec": a_codec, "present": True, "enabled": False}
                    log("[%s]   Audio stream present (%s) but DISABLED in config.", cam_name, a_codec)
                else:
                    cam["ffprobe_audio"] = {"present": False, "enabled": False}
                    log("[%s]   No audio stream (audio disabled — OK).", cam_name)

            self._probe_remote_stream(cam, cam_name, ffprobe_bin, log)

            if "UP_name" in cam:
                ## Remember the stream's size: a portrait camera is offered portrait sizes at the next bridge start
                try:
                    if cam.get("ffprobe_video") and HKDevicesCameraUniFi.remember_stream_size(indigo.devices[int(cam["UP_deviceId"])], cam["ffprobe_video"]):
                        self.logger.info("[%s] UniFi stream is %sx%s - restart its bridge to offer HomeKit %s sizes",
                                         cam_name, cam["ffprobe_video"].get("width"), cam["ffprobe_video"].get("height"),
                                         "portrait" if cam["ffprobe_video"].get("height", 0) > cam["ffprobe_video"].get("width", 0) else "landscape")
                except Exception:
                    self.logger.debug("[%s] couldn't save the UniFi stream size", cam_name, exc_info=True)
                if HKDevicesCameraUniFi.choose_home_stream(cam, log):
                    probe_list.append(cam)
                    continue
                self._probe_unifi_low_stream(cam, cam_name, ffprobe_bin, log)

        if not debug_only:
            log("=" * 100)
            log("Camera Stream Check Complete")
            log("=" * 100)

    def _probe_unifi_low_stream(self, cam, cam_name, ffprobe_bin, log):
        """UniFi: check the Low Protect stream used away from home (re-encoded to HomeKit's bitrate).
        Sets cam["ffprobe_low"], or clears cam["unifi_low_url"] if it can't be read."""
        import json
        import subprocess
        low_url = cam.get("unifi_low_url")
        cam["ffprobe_low"] = None
        if not low_url:
            self.logger.info("[%s] No UniFi Low stream - away from home the full stream will be used, which may not play on mobile data. Enable the Low RTSP stream for this camera.", cam_name)
            return
        cmd = [ffprobe_bin, "-rtsp_transport", "tcp", "-v", "error", "-select_streams", "v:0",
               "-show_entries", "stream=codec_name,width,height,pix_fmt,profile,level", "-of", "json", "-i", low_url]
        try:
            result = subprocess.run(cmd, capture_output=True, timeout=15)
            video = json.loads(result.stdout.decode(errors="replace")).get("streams", [{}])[0]
        except Exception:
            video = {}
        if not video.get("width"):
            self.logger.warning("[%s] UniFi Low stream could not be read - away from home the full stream will be used.", cam_name)
            cam["unifi_low_url"] = ""
            return
        cam["ffprobe_low"] = {
            "codec": video.get("codec_name", "unknown"),
            "width": video.get("width", 0),
            "height": video.get("height", 0),
            "pix_fmt": video.get("pix_fmt", "unknown"),
            "profile": video.get("profile", "unknown"),
            "level": video.get("level", -1),
            "copy_safe": False,
        }
        self.logger.info("[%s] ✓ UniFi remote viewing: Low stream %sx%s %s (re-encoded to the bitrate HomeKit asks for)",
                         cam_name, video.get("width"), video.get("height"), video.get("codec_name"))

    def _probe_remote_stream(self, cam, cam_name, ffprobe_bin, log):
        """BlueIris: check the stream chosen for remote / low-bandwidth viewing really resizes and
        holds a low bitrate (&h= and &kbps=).  A 'Direct-to-wire' or quality-based encoder profile
        ignores &kbps= (seen: 640x360 at 1-2.5 Mbps when 132k was asked for), so it can't be used.
        Sets cam["remote_stream"] to the stream number to use, or None."""
        import json
        import subprocess

        cam["remote_stream"] = None
        stream_source = cam.get("stream_source", "")
        choice = str(self.pluginPrefs.get("bi_remote_stream", "0"))
        if "&stream=2" not in stream_source or choice not in ("0", "1"):
            return
        test_kbps, test_secs = 132, 6
        test_source = stream_source.replace("&stream=2", f"&stream={choice}") + f"&h=360&kbps={test_kbps}"
        ffmpeg_bin = os.path.join(os.path.dirname(ffprobe_bin), "ffmpeg")
        fix = (f"In BlueIris Settings > Web server > Advanced > Encoding, set Stream {choice} to H.264, untick 'Direct-to-wire' "
               "and target bitrate (not quality), or choose another stream in Plugin Config.  Remote / mobile viewing will use Stream 2.")
        try:
            result = subprocess.run([ffprobe_bin, "-rtsp_transport", "tcp", "-v", "error", "-select_streams", "v:0",
                                     "-show_entries", "stream=codec_name,width,height,pix_fmt", "-of", "json", "-i", test_source],
                                    capture_output=True, timeout=15)
            video = (json.loads(result.stdout.decode(errors="replace") or "{}").get("streams") or [{}])[0]
            codec, height = video.get("codec_name"), int(video.get("height", 0) or 0)
            if not codec:   ## nothing came back: not a setting problem (e.g. BlueIris busy, or a timeout)
                reason = (result.stderr.decode(errors="replace").strip().splitlines() or ["no video returned"])[-1]
                self.logger.warning("[%s] Remote viewing: could not read BlueIris Stream %s to check it (%s).  Remote / mobile viewing will use Stream 2 "
                                    "until the next check (plugin restart, or 'Check Camera Stream Compatibility').", cam_name, choice, reason[:200])
                return
            if not (codec == "h264" and video.get("pix_fmt") == "yuv420p" and 0 < height <= 400):
                self.logger.warning("[%s] Remote viewing: BlueIris Stream %s did not resize (asked for 360 high, got %sx%s %s).  %s",
                                    cam_name, choice, video.get("width"), height, codec, fix)
                return
            sample = subprocess.run([ffmpeg_bin, "-v", "error", "-rtsp_transport", "tcp", "-i", test_source, "-t", str(test_secs),
                                     "-map", "0:v:0", "-c", "copy", "-f", "h264", "-"], capture_output=True, timeout=test_secs + 15)
            measured_kbps = len(sample.stdout) * 8 // (test_secs * 1000)
        except Exception as error:
            self.logger.warning("[%s] Remote viewing: could not check BlueIris Stream %s (%s).  Remote / mobile viewing will use Stream 2.",
                                cam_name, choice, error)
            return
        if 0 < measured_kbps <= test_kbps * 3:
            cam["remote_stream"] = choice
            log("[%s]   Remote viewing: ✓ BlueIris Stream %s resizes and limits bitrate (%sx%s, %sk when %sk asked for).",
                cam_name, choice, video.get("width"), height, measured_kbps, test_kbps)
        else:
            self.logger.warning("[%s] Remote viewing: BlueIris Stream %s ignores the bitrate HomeKit asks for (%sk when %sk asked for).  %s",
                                cam_name, choice, measured_kbps, test_kbps, fix)

    ########################################
    ## mDNS Troubleshooting
    ########################################
    ########################################
    ## mDNS Troubleshooting
    ########################################
    def Menu_pairing_troubleshoot(self, *args, **kwargs):
        """Troubleshoot 4: report HomeKit pairing / security key state for every bridge.
        Gathers each bridge's saved busy_home_<id>.state file and running driver first, then reports:
        summary, Home users (controllers) across all bridges, connected devices / hubs, per-bridge
        detail (expanded only when something is wrong), result, and a guide to common issues.
        Never logs private keys - public keys and controller ids are shortened."""
        try:
            import json
            import datetime
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric import ed25519

            log = self.logger

            def short(value, length=8):
                text = str(value)
                return text[:length] + "…" if len(text) > length else text

            def raw_public(public_key):
                return public_key.public_bytes(encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)

            def when(value):
                if not value:
                    return "never"
                if value.date() == datetime.date.today():
                    return value.strftime("%H:%M:%S")
                return value.strftime("%Y-%m-%d %H:%M")

            def ip_of(address):
                return address[0] if isinstance(address, tuple) else str(address)

            def is_admin_props(props):
                try:
                    return bool(int(props.get("permissions", 0)) & 0x01)
                except (TypeError, ValueError, AttributeError):
                    return False

            def heading(title):
                log.info("")
                log.info(f"{title}")
                log.info("─" * 110)

            fix_reset = "🛠️  Fix: remove the bridge in the Home app → plugin menu 'Reset Accessory / Bridge' → re-add with Show QR Code."

            ## ─────────────────────────── Gather ───────────────────────────
            drivers_by_id = {str(driver.indigodeviceid): driver for driver in list(self.driver_multiple) if driver is not None}
            bridges = []
            for device in indigo.devices.iter("self"):
                if device.deviceTypeId != "homeKitBridgeDevice":
                    continue
                uniqueID = str(device.pluginProps.get("bridgeUniqueID", ""))
                bridge = {"name": device.name, "indigo_id": device.id, "uid": uniqueID, "enabled": device.enabled,
                          "status": device.states.get("Status", ""), "errors": [], "warnings": [],
                          "file": None, "file_keys_ok": False, "driver": None}

                ## Saved state file
                state_file = os.path.join(self.pluginprefDirectory, f"busy_home_{uniqueID}.state")
                bridge["state_file"] = state_file
                if not os.path.exists(state_file):
                    if device.enabled:
                        bridge["errors"].append(("Saved state file is missing.  If this bridge was already in the Home app its keys are gone and Home cannot connect.", fix_reset))
                else:
                    stat = os.stat(state_file)
                    bridge["file_saved"] = datetime.datetime.fromtimestamp(stat.st_mtime)
                    try:
                        with open(state_file, "r", encoding="utf8") as file_handle:
                            saved = json.load(file_handle)
                    except Exception as error:
                        saved = None
                        bridge["errors"].append((f"Saved state file cannot be read ({error}) - it is corrupt.", fix_reset))
                    if saved is not None:
                        clients = saved.get("paired_clients", {}) or {}
                        if "client_properties" in saved:
                            props = saved.get("client_properties") or {}
                            admins = {client for client in clients if is_admin_props(props.get(client, {}))}
                        else:
                            admins = set(clients)  ## older state files: pyhap treats every pairing as admin
                        bridge["file"] = {"mac": saved.get("mac", ""), "config_version": saved.get("config_version"),
                                          "clients": set(clients), "admins": admins, "public_key": saved.get("public_key")}
                        try:
                            private_key = ed25519.Ed25519PrivateKey.from_private_bytes(bytes.fromhex(saved["private_key"]))
                            if raw_public(private_key.public_key()).hex() == saved.get("public_key"):
                                bridge["file_keys_ok"] = True
                            else:
                                bridge["errors"].append(("Saved private and public keys do not match - the state file is corrupt.", fix_reset))
                        except Exception as error:
                            bridge["errors"].append((f"Saved bridge keys are invalid ({error}) - the state file is corrupt.", fix_reset))
                        for client, key in clients.items():
                            try:
                                if len(bytes.fromhex(key)) != 32:
                                    bridge["errors"].append((f"Saved key for Home user {short(client)} has the wrong length.", fix_reset))
                            except (TypeError, ValueError):
                                bridge["errors"].append((f"Saved key for Home user {short(client)} is not valid.", fix_reset))
                        if clients and not admins:
                            bridge["errors"].append(("Saved pairings have no owner/admin - Home cannot manage this bridge.", fix_reset))

                ## Running driver
                driver = drivers_by_id.get(uniqueID)
                if driver is not None:
                    state = driver.state
                    clients = {str(client): client for client in dict(state.paired_clients)}
                    run = {"mac": state.mac, "port": state.port, "address": state.address, "config_version": state.config_version,
                           "paired": state.paired, "clients": set(clients),
                           "admins": {name for name, client in clients.items() if state.is_admin(client)},
                           "public_key": raw_public(state.public_key).hex(),
                           "successes": {str(client): value for client, value in dict(getattr(driver, "verify_successes", {})).items()},
                           "failures": list(getattr(driver, "verify_failures", [])), "connections": [],
                           "wrong_bridge": dict(getattr(driver, "wrong_bridge", {}))}   ## (device ip, bridge it wanted) -> [count, first, last]
                    for proto in list(driver.http_server.connections.values()):
                        handler = proto.handler
                        peer = proto.peername[0] if proto.peername else "?"
                        if handler and handler.is_encrypted:
                            run["connections"].append((peer, str(handler.client_uuid), str(handler.client_uuid) in clients))
                        else:
                            run["connections"].append((peer, None, False))
                    bridge["driver"] = run

                    if not run["paired"]:
                        bridge["warnings"].append(("Bridge is NOT paired - it is waiting to be added.",
                                                   "🛠️  Fix: if it should already be in Home, Home's copy is stale - remove it in the Home app, then re-add with Show QR Code.  If it is new, add it now with Show QR Code."))
                    elif not run["admins"]:
                        bridge["errors"].append(("Running pairings have no owner/admin - Home cannot manage this bridge.", fix_reset))
                    if bridge["file"] is not None:
                        differs = []
                        if bridge["file"]["mac"] != run["mac"]:
                            differs.append("MAC")
                        if bridge["file_keys_ok"] and bridge["file"]["public_key"] != run["public_key"]:
                            differs.append("bridge keys")
                        if bridge["file"]["clients"] != run["clients"]:
                            differs.append("Home users")
                        if differs:
                            bridge["errors"].append((f"Running bridge and saved state file differ ({', '.join(differs)}) - changes are not being saved and will be lost on restart.",
                                                     "🛠️  Fix: check the state folder is writable and the disk is not full, then restart the plugin."))
                    not_paired_ips = sorted({ip_of(address) for _, address, _, reason in run["failures"] if reason.startswith("not paired")})
                    if not_paired_ips:
                        bridge["errors"].append((f"Device(s) at {', '.join(not_paired_ips)} tried to connect with a pairing this bridge does not have.",
                                                 "🛠️  Fix: if other devices connect fine, restart the device / Home hub at that IP.  If nothing connects, remove the bridge in the Home app → 'Reset Accessory / Bridge' → re-add with Show QR Code."))
                    if any(reason.startswith("bad signature") for _, _, _, reason in run["failures"]):
                        bridge["errors"].append(("A Home user's key no longer matches the one saved for it.", fix_reset))
                elif device.enabled:
                    bridge["errors"].append(("Bridge is enabled but not running.", "🛠️  Fix: check the Indigo log for start-up errors, then disable / enable the bridge device or restart the plugin."))
                bridges.append(bridge)

            running = [bridge for bridge in bridges if bridge["driver"] is not None]
            paired = [bridge for bridge in running if bridge["driver"]["paired"]]  ## an unpaired (new) bridge has no Home users yet

            ## Home devices using an old port: they reach another bridge, which shows the one they wanted as No Response.
            ## Reported on the bridge they wanted; still happening (within 10 minutes) is an error, stopped is a warning.
            saved_ports, ports_error = self._load_bridge_ports()
            port_moves = dict(getattr(self, "_bridge_port_moves", {}))   ## bridge id -> (usual port, port it moved to) at start
            by_uid = {bridge["uid"]: bridge for bridge in bridges}
            wrong_port = []
            for bridge in running:
                unknown = {}   ## device ip -> [bridge numbers it named that aren't bridges here, count, first, last]
                for (ip, wanted), (count, first, last) in bridge["driver"]["wrong_bridge"].items():
                    wrong_port.append((ip, wanted, bridge, count, first, last))
                    fix = (f"🛠️  Fix: restart the device at {ip} (if it's your Home hub: the Apple TV / HomePod) so it looks the bridges up again.  "
                           f"Run this report again a few minutes later: it should stop.")
                    if wanted in by_uid:   ## one of our bridges: reported on that bridge, as its accessories show No Response
                        wanted_name = by_uid[wanted]["name"]
                        problem = (f"Device {ip} looks for {wanted_name} on port {bridge['driver']['port']}, an old port for it, and reaches "
                                   f"{bridge['name']} instead: {count}× from {when(first)} to {when(last)}.  {wanted_name}'s accessories show as No Response from that device.")
                        if (datetime.datetime.now() - last).total_seconds() < 600:
                            by_uid[wanted]["errors"].append((problem, fix))
                        else:
                            by_uid[wanted]["warnings"].append((problem + "  It has stopped.", "ℹ️  Nothing to do unless it starts again."))
                    else:                  ## not a bridge here (deleted, another Indigo Mac's, or a bad client): one line per device
                        entry = unknown.setdefault(ip, [[], 0, first, last])
                        entry[0].append(wanted)
                        entry[1] += count
                        entry[2], entry[3] = min(entry[2], first), max(entry[3], last)
                for ip, (numbers, count, first, last) in unknown.items():
                    named = ", ".join(sorted(numbers)[:5]) + (f" and {len(numbers) - 5} more" if len(numbers) > 5 else "")
                    bridge["warnings"].append((f"Device {ip} reached {bridge['name']} looking for bridge{'s' if len(numbers) != 1 else ''} that "
                                               f"{'aren' if len(numbers) != 1 else 'isn'}'t here ({named}): {count}× from {when(first)} to {when(last)}.  "
                                               f"Usually a bridge you've deleted, one on another Indigo Mac, or a device that isn't a Home app.",
                                               f"ℹ️  If it's a Home hub, restart it.  Otherwise nothing to do."))
                if bridge["uid"] in port_moves:
                    usual, moved_to = port_moves[bridge["uid"]]
                    bridge["warnings"].append((f"Moved from its usual port {usual} to {moved_to} at start ({usual} wasn't free).  "
                                               f"Home devices that remember {usual} may reach the wrong bridge, or none.",
                                               "🛠️  Fix: restart your Home hub (Apple TV / HomePod) so it finds the bridge on its new port.  It keeps the new port from now on."))
                elif bridge["uid"] in saved_ports and saved_ports[bridge["uid"]] != bridge["driver"]["port"]:
                    bridge["warnings"].append((f"Running on port {bridge['driver']['port']}, but {saved_ports[bridge['uid']]} is saved for it (the file was changed after it started).",
                                               "🛠️  Fix: restart the plugin to use the saved port, then restart your Home hub."))

            ## Duplicate MACs (state file copied between bridges)
            mac_owners = {}
            for bridge in bridges:
                if bridge["file"]:
                    mac_owners.setdefault(bridge["file"]["mac"], []).append(bridge)
            for mac, owners in mac_owners.items():
                if len(owners) > 1:
                    for owner in owners:
                        others = ", ".join(other["name"] for other in owners if other is not owner)
                        owner["errors"].append((f"Shares MAC {mac} with {others} - a state file was copied between bridges, so Home cannot tell them apart.",
                                                "🛠️  Fix: use 'Reset Accessory / Bridge' on all but one of them, then re-add those in the Home app."))

            ## Home users across all running bridges
            users = {}
            for bridge in running:
                run = bridge["driver"]
                for client in run["clients"]:
                    user = users.setdefault(client, {"admin": False, "bridges": set(), "last": None, "ips": set()})
                    user["admin"] |= client in run["admins"]
                    user["bridges"].add(bridge["name"])
                    if client in run["successes"]:
                        last_time, address = run["successes"][client]
                        user["ips"].add(ip_of(address))
                        if user["last"] is None or last_time > user["last"]:
                            user["last"] = last_time
                for peer, client, known in run["connections"]:
                    if client and known:
                        users.setdefault(client, {"admin": False, "bridges": set(), "last": None, "ips": set()})["ips"].add(peer)

            ## Connected devices across all running bridges
            peers = {}
            for bridge in running:
                for peer, client, known in bridge["driver"]["connections"]:
                    entry = peers.setdefault(peer, {"clients": set(), "bridges": set(), "unverified": 0})
                    entry["bridges"].add(bridge["name"])
                    if client:
                        entry["clients"].add(client)
                    else:
                        entry["unverified"] += 1

            ## ─────────────────────────── Report ───────────────────────────
            log.info(u"{0:=^110}".format(""))
            log.info(u"{0:^110}".format("🔐  HomeKit Pairing & Security Keys  —  Troubleshoot 4  🔐"))
            log.info(u"{0:=^110}".format(""))

            heading("🖥️  System")
            log.info(f"   HomeKitLink Siri {self.pluginVersion}   ·   macOS {platform.mac_ver()[0] or platform.platform()}")
            log.info(f"   💾 State folder: {self.pluginprefDirectory}")
            if os.access(self.pluginprefDirectory, os.W_OK):
                log.info("   ✅ State folder is writable - pairings and keys can be saved.")
            else:
                log.warning("   ❌ State folder is NOT writable - new pairings and keys cannot be saved and will be lost on restart.")
            log.info("   ℹ️  The setup code / QR code changes every time the plugin starts.  Always use the one on Show QR Code.")

            heading(f"📋 Bridge Summary  ({len(bridges)} bridge{'s' if len(bridges) != 1 else ''}, {len(running)} running)")
            name_width = min(max((len(bridge["name"]) for bridge in bridges), default=10), 45)
            for bridge in bridges:
                run = bridge["driver"]
                if bridge["errors"]:
                    icon = "❌"
                    detail = f"{len(bridge['errors'])} problem{'s' if len(bridge['errors']) != 1 else ''} - see details below"
                elif not bridge["enabled"]:
                    icon, detail = "⏸️ ", "disabled"
                elif bridge["warnings"]:
                    icon, detail = "⚠️ ", "needs attention - see details below"
                else:
                    icon = "✅"
                    connected = {peer for peer, client, known in run["connections"] if client and known}
                    detail = (f"paired · {len(run['clients'])} Home user{'s' if len(run['clients']) != 1 else ''} ({len(run['admins'])} owner) · "
                              f"{len(connected)} device{'s' if len(connected) != 1 else ''} connected · 0 failed connections")
                log.info(f"   {icon} {bridge['name'][:name_width]:<{name_width}}   {detail}")

            heading("👥 Home Users paired with your bridges")
            log.info("   Each entry is a person (Apple Account) in your Home, not a device.  Their devices and Home hubs all use the same identity.")
            if not users:
                log.info("   (no running bridge is paired)")
            for client, user in sorted(users.items(), key=lambda item: (not item[1]["admin"], item[0])):
                role = "👑 Owner/admin" if user["admin"] else "👤 Shared user"
                coverage = f"on {len(user['bridges'])}/{len(paired)} paired bridges"
                if user["last"]:
                    seen = f"✅ last connected {when(user['last'])} from {', '.join(sorted(user['ips']))}"
                elif user["ips"]:
                    seen = f"✅ connected now from {', '.join(sorted(user['ips']))}"
                elif user["admin"]:
                    seen = "⏳ not connected since plugin start"
                else:
                    seen = "⏳ not connected since plugin start  (normal - shared users usually connect through the Home hub)"
                log.info(f"   {role}   {short(client)}   {coverage}   {seen}")
                if len(user["bridges"]) < len(paired):
                    missing = sorted(bridge["name"] for bridge in paired if bridge["name"] not in user["bridges"])
                    log.warning(f"      ⚠️  Missing from: {', '.join(missing)}.  That bridge may have been offline when this person was added or removed in the Home app.")
                    log.warning("      🛠️  In the Home app: Home Settings → remove and re-invite this person, or remove / re-add the bridge(s) listed.")

            heading("📡 Connected Devices / Home Hubs")
            if not peers:
                log.warning("   ⚠️  Nothing is connected to any bridge right now.")
                log.warning("      Without a connected Home hub (Apple TV / HomePod), remote access and automations will not work and accessories may show 'No Response'.")
                log.warning("      🛠️  Check the Home hub is on and on the same network, then run Troubleshoot 2 and 3.")
            for peer, entry in sorted(peers.items(), key=lambda item: -len(item[1]["bridges"])):
                identities = ", ".join(("👑 " if users.get(client, {}).get("admin") else "👤 ") + short(client) for client in sorted(entry["clients"])) or "not verified yet"
                note = ""
                if running and len(entry["bridges"]) == len(running) and entry["clients"]:
                    note = "  ← connected to every bridge: probably your Home hub (Apple TV / HomePod)"
                log.info(f"   🔗 {peer:<15}   as {identities}   connected to {len(entry['bridges'])}/{len(running)} bridges{note}")
                if entry["unverified"]:
                    log.info(f"      ⏳ {entry['unverified']} connection(s) still pairing / verifying, or rejected.")

            heading("🔌 Bridge Ports  (each bridge keeps its port; a Home device using an old one reaches the wrong bridge)")
            ports_file = self._bridge_ports_file()
            ports_ok = True
            ## The fix for a bad file: the ports bridges run on now (what Home devices know), plus saved ports of stopped bridges
            running_ports = {bridge["uid"]: bridge["driver"]["port"] for bridge in running}
            rebuilt = dict(running_ports)
            for uid, port in saved_ports.items():
                if uid not in rebuilt and port not in rebuilt.values():
                    rebuilt[uid] = port
            rebuild_fix = ("      🛠️  Fix: replace the file's contents with the line below (the ports bridges are running on now, "
                           "which Home devices already know), then restart the plugin.  Don't just delete the file: bridges would get new ports in start order.")
            def show_rebuild():
                log.info(rebuild_fix)
                log.info(f"         {ports_file}")
                log.info(f"         {json.dumps(rebuilt, sort_keys=True)}")
            if ports_error:
                ports_ok = False
                log.warning(f"   ❌ {os.path.basename(ports_file)} can't be used ({ports_error}).  Bridges get free ports without saving them, and may move.  The file is left as it is.")
                show_rebuild()
            elif not os.path.exists(ports_file):
                ports_ok = False
                log.warning(f"   ⚠️  {os.path.basename(ports_file)} is missing: it's saved the next time a bridge starts, and bridges may move until then.")
                show_rebuild()
            else:
                log.info(f"   💾 {os.path.basename(ports_file)}: {len(saved_ports)} bridge{'s' if len(saved_ports) != 1 else ''} saved")
            shared = {}
            for uid, port in saved_ports.items():
                shared.setdefault(port, []).append(uid)
            for port, uids in shared.items():
                if len(uids) > 1:
                    ports_ok = False
                    log.warning(f"   ❌ Port {port} is saved for more than one bridge: {', '.join(uids)}.  Only one can use it.")
                    show_rebuild()
            gone = sorted(uid for uid in saved_ports if uid not in by_uid)
            if gone:
                log.info(f"   ℹ️  Saved ports kept for bridges that no longer exist: {', '.join(f'{uid} ({saved_ports[uid]})' for uid in gone)}.  Harmless: those ports just aren't reused.")
            for bridge in running:
                saved_port = saved_ports.get(bridge["uid"])
                note = "saved ✅" if saved_port == bridge["driver"]["port"] else (f"⚠️  saved port is {saved_port}" if saved_port else "not saved")
                if bridge["uid"] in port_moves:
                    note += f"   ⚠️  moved from {port_moves[bridge['uid']][0]} at start"
                log.info(f"   {bridge['name'][:name_width]:<{name_width}}   ID {bridge['uid']}   port {bridge['driver']['port']}   {note}")
                if saved_port != bridge["driver"]["port"] or bridge["uid"] in port_moves:
                    ports_ok = False
            if ports_ok:
                log.info("   ✅ Every running bridge is on its saved port, and the saved ports are all different.")
            if wrong_port:
                log.warning(f"   🚫 Home devices that reached the wrong bridge since plugin start: {len(wrong_port)}")
                newest = sorted(wrong_port, key=lambda item: item[5], reverse=True)
                for ip, wanted, bridge, count, first, last in newest[:10]:
                    wanted_name = by_uid[wanted]["name"] if wanted in by_uid else f"Bridge {wanted} (not a bridge here)"
                    log.warning(f"      {ip:<15}   wanted {wanted_name}   reached {bridge['name']} (port {bridge['driver']['port']})   {count}×   {when(first)} – {when(last)}")
                if len(newest) > 10:
                    log.warning(f"      … and {len(newest) - 10} more (the 10 most recent are shown)")
            else:
                log.info("   ✅ No Home device has reached the wrong bridge since plugin start.")

            heading("🔍 Bridge Details")
            for bridge in bridges:
                run = bridge["driver"]
                saved = bridge["file"]
                if not bridge["enabled"] and not bridge["errors"]:
                    log.info(f"   ⏸️  {bridge['name']}  ·  ID {bridge['uid']}  ·  disabled")
                    continue
                if not bridge["errors"] and not bridge["warnings"]:
                    log.info(f"   ✅ {bridge['name']}  ·  ID {bridge['uid']}  ·  MAC {run['mac']}  ·  port {run['port']}  ·  config v{run['config_version']}"
                             f"  ·  🔑 keys ✅  ·  💾 saved {when(bridge.get('file_saved'))}, in sync ✅")
                    continue
                icon = "❌" if bridge["errors"] else "⚠️ "
                log.warning(f"   {icon} {bridge['name']}  ·  Indigo ID {bridge['indigo_id']}  ·  Bridge ID {bridge['uid']}  ·  Status {bridge['status']}")
                if saved:
                    log.info(f"      💾 Saved:   MAC {saved['mac']} · config v{saved['config_version']} · {len(saved['clients'])} Home users ({len(saved['admins'])} owner)"
                             f" · keys {'✅' if bridge['file_keys_ok'] else '❌'} · saved {when(bridge.get('file_saved'))}")
                else:
                    log.info(f"      💾 Saved:   no readable state file ({os.path.basename(bridge['state_file'])})")
                if run:
                    log.info(f"      ⚙️  Running: MAC {run['mac']} · {run['address']}:{run['port']} · config v{run['config_version']} · "
                             f"{'paired' if run['paired'] else 'NOT paired (advertising as available to add)'} · {len(run['clients'])} Home users ({len(run['admins'])} owner)")
                    for client in sorted(run["clients"]):
                        role = "👑" if client in run["admins"] else "👤"
                        live = "🔗 connected" if any(c == client for _, c, _ in run["connections"]) else "not connected"
                        last = run["successes"].get(client)
                        log.info(f"         {role} {short(client)}   {live}   last verified {when(last[0]) if last else 'never'}{' from ' + ip_of(last[1]) if last else ''}")
                    for peer, client, known in run["connections"]:
                        if client and not known:
                            log.warning(f"         🔗 {peer} connected as {short(client)}, who is no longer paired with this bridge")
                    if run["failures"]:
                        log.warning(f"      🚫 Failed connection attempts since plugin start: {len(run['failures'])} (latest {min(len(run['failures']), 10)} shown)")
                        for failed_at, address, client, reason in run["failures"][-10:]:
                            log.warning(f"         {when(failed_at)}   {ip_of(address):<15}   as {short(client)}   {reason}")
                else:
                    log.info("      ⚙️  Running: not running")
                for problem, fix in bridge["errors"]:
                    log.warning(f"      ❌ {problem}")
                    log.info(f"         {fix}")
                for problem, fix in bridge["warnings"]:
                    log.warning(f"      ⚠️  {problem}")
                    log.info(f"         {fix}")

            leftovers = []
            known_ids = {bridge["uid"] for bridge in bridges}
            for file in sorted(glob(os.path.join(self.pluginprefDirectory, "busy_home_*.state"))):
                if os.path.basename(file)[len("busy_home_"):-len(".state")] not in known_ids:
                    leftovers.append(os.path.basename(file))
            if leftovers:
                log.info(f"   🗂️  Leftover state files with no bridge device: {', '.join(leftovers)}  (remove with 'Delete residual States Files')")

            heading("🩺 Result")
            error_count = sum(len(bridge["errors"]) for bridge in bridges)
            warning_count = sum(len(bridge["warnings"]) for bridge in bridges)
            if error_count:
                log.warning(f"   ❌ {error_count} problem{'s' if error_count != 1 else ''} found - see the 🛠️ fixes under 🔍 Bridge Details above.")
            if warning_count:
                log.warning(f"   ⚠️  {warning_count} item{'s need' if warning_count != 1 else ' needs'} attention - see 🔍 Bridge Details above.")
            if not error_count and not warning_count:
                log.info("   ✅ All bridges are paired, their keys are valid and saved, and no failed connections were seen.")
                log.info("   ℹ️  Pairing and security keys are not the problem.  If Home shows 'No Response', run Troubleshoot 2 (network) and 3 (mDNS).")

            heading("📖 Common HomeKit Issues Explained")
            guide = [
                ("'No Response' on accessories",
                 "Almost always network / discovery (mDNS) or the Home hub, not keys.  If this report is all ✅, run Troubleshoot 2 and 3 and check the Home hub is online."),
                ("'No Response' on one bridge, everything looks fine",
                 "Check 🔌 Bridge Ports above: a Home device (often the hub) still using an old port for the bridge reaches another bridge instead.  Restart that device."),
                ("'Accessory already added' / bridge will not add",
                 "The bridge is already paired with a Home (only one Home at a time).  Remove it in the Home app first, or use 'Reset Accessory / Bridge'."),
                ("'Setup code incorrect' / QR code will not scan",
                 "The code changes on every plugin restart.  Re-open Show QR Code and use the current one.  The bridge must show 'Ready to add'."),
                ("Failed connections: 'not paired with this bridge'",
                 "A device is using a pairing the bridge no longer has - usually the bridge was reset or its state file deleted / restored while still in Home.  Restart that device; if nothing connects, remove and re-add the bridge."),
                ("Failed connections: 'bad signature'",
                 "A Home user's key changed (e.g. Apple Account reset).  Remove and re-add the bridge."),
                ("Shared users show '⏳ not connected'",
                 "Normal.  People you invite usually reach accessories through the Home hub, which uses the owner's identity."),
                ("Same 👑 owner connected from several IPs",
                 "Normal.  The Home hub(s) and the owner's own iPhone / iPad / Mac all use the owner's identity."),
                ("A Home user missing from some bridges",
                 "That bridge was offline when the person was added / removed in Home.  Re-invite the person, or remove and re-add the bridge."),
                ("Bridges sharing a MAC",
                 "A state file was copied between bridges (e.g. a restored backup).  Reset all but one."),
                ("Pairings lost after every restart",
                 "The state folder is not writable or the disk is full - the ✅ writable check above must pass."),
                ("High 'config v' number",
                 "Normal.  It increases each time published devices change so Home reloads them."),
            ]
            for title, text in guide:
                log.info(f"   💡 {title}")
                log.info(f"      {text}")

            log.info("")
            log.info(u"{0:=^110}".format(" Troubleshoot 4 complete "))
        except Exception:
            self.logger.exception("Error in Pairing / Security Keys troubleshooting")

    def Menu_mDNS_troubleshoot(self, *args, **kwargs):
        """Standalone mDNS troubleshooting function callable from the plugin menu.
        Runs through a series of diagnostic checks and logs the results."""
        try:
            import socket
            from zeroconf._utils.net import get_all_addresses, get_all_addresses_v6

            self.logger.info(u"{0:=^190}".format(""))
            self.logger.info(u"{0:=^190}".format(" mDNS Troubleshooting "))
            self.logger.info(u"{0:=^190}".format(""))

            ## ── Step 1: System information ──
            self.logger.info(u"{0:=^130}".format(" System Information "))
            self.logger.info(f"  macOS version:   {platform.mac_ver()[0] or platform.platform()}")
            self.logger.info(f"  Python version:  {sys.version}")
            self.logger.info(f"  Architecture:    {platform.machine()}")

            ## ── Step 2: Log current plugin advanced settings ──
            self.logger.info(u"{0:=^130}".format(" Advanced Settings: "))

            self.logger.info(f"Selected IP version: {self.select_ip_version}")

            if isinstance(self.select_interfaces, list):
                self.logger.info(f"Select interfaces: {self.select_interfaces}")
            else:
                self.logger.info(f"Select interfaces: {self.select_interfaces if self.select_interfaces != InterfaceChoice.All else 'None'}")

            # Derive default_listen_address from IP version
            if self.select_ip_version == IPVersion.V4Only:
                default_listen_address = "0.0.0.0"
            elif self.select_ip_version == IPVersion.V6Only:
                default_listen_address = "::"
            else:
                default_listen_address = None
            self.logger.info(f"  default_listen_address:         {default_listen_address}")

            # IP version recommendation
            if self.select_ip_version == IPVersion.V4Only:
                self.logger.info(f"  \u26a0 ip_version is {self.select_ip_version} Good.  The HAP server is IPv4-only. Selecting anything else means that IPv6 mDNS sockets are created but serve no purpose. IPVersion.V4Only is strongly recommended.")
            elif self.select_ip_version == IPVersion.V6Only:
                self.logger.warning(f"  \u26a0 ip_version is {self.select_ip_version}.  The HAP server is IPv4-only and cannot serve IPv6 connections. This setting will likely cause issues. IPVersion.V4Only is strongly recommended.")
            else:
                self.logger.warning(f"  \u26a0 ip_version is {self.select_ip_version}.  The HAP server is IPv4-only. IPv6 mDNS sockets will be created but serve no purpose. IPVersion.V4Only is strongly recommended.")

            self.logger.info(f"HKLS Advertised Ip address: {self.HAPAdvertised_ipaddress}")
            self.logger.info(f"HKLS Server Ipaddress: {self.HAPServeripaddress}")

            if self.HAPAdvertised_ipaddress is None and self.HAPServeripaddress is None:
                self.logger.info("HKLS Advertised Ipaddress and HKLS Server Ipaddress are None, which is acceptable. The server will decide the best option.")
            elif self.HAPServeripaddress is not None and self.HAPAdvertised_ipaddress is not None:
                if self.HAPServeripaddress not in self.HAPAdvertised_ipaddress:
                    self.logger.warning(f"It would seem that your IP address running HomeKit ({self.HAPServeripaddress}) is not in the advertised IP addresses ({self.HAPAdvertised_ipaddress}).  This will likely cause issues.")
                else:
                    self.logger.info(f"HKLS Server IP ({self.HAPServeripaddress}) is in the advertised addresses. Good.")

            self.logger.info(f"Starting Port Number: {self.startingPortNumber}")
            self.logger.info(f"Ports currently in use: {self.portsinUse}")

            ## ── Step 3: Log running bridges and drivers ──
            self.logger.info(u"{0:=^130}".format(" Running Bridges / Drivers "))
            self.logger.info(f"Number of active drivers: {len(self.driver_multiple)}")
            self.logger.info(f"Number of active bridges: {len(self.bridge_multiple)}")
            for idx, driver in enumerate(self.driver_multiple):
                try:
                    self.logger.info(f"  Driver[{idx}]: port={driver.state.port}, address={driver.state.address}, mac={driver.state.mac}, paired={driver.state.paired}")
                except Exception:
                    self.logger.info(f"  Driver[{idx}]: unable to read state")

            ## ── Step 4: Enumerate network adapters (filtered) ──
            self.logger.info(u"{0:=^130}".format(" Network Adapters (ifaddr) "))
            try:
                skipped_adapters = {}  # name -> count of skipped IPs
                for adapter in ifaddr.get_adapters():
                    for ip in adapter.ips:
                        ip_str = ip.ip if isinstance(ip.ip, str) else ip.ip[0]
                        ip_version_str = "IPv4" if ip.is_IPv4 else "IPv6"
                        # Filter out noisy adapters: utun*, awdl*, llw*, ap* (tunnel/virtual interfaces)
                        # and link-local IPv6 on loopback — keep all IPv4 and non-link-local IPv6
                        name = adapter.nice_name
                        if name.startswith(("utun", "awdl", "llw", "ap")):
                            skipped_adapters[name] = skipped_adapters.get(name, 0) + 1
                            continue
                        self.logger.info(f"  {name:<20} {ip_version_str:<5}  {ip_str}")
                if skipped_adapters:
                    names = ", ".join(f"{n}({c})" for n, c in sorted(skipped_adapters.items()))
                    self.logger.info(f"  (filtered {sum(skipped_adapters.values())} virtual/tunnel adapter entries: {names})")
            except Exception:
                self.logger.error("Failed to enumerate network adapters", exc_info=True)

            ## ── Step 5: Zeroconf detected addresses ──
            self.logger.info(u"{0:=^130}".format(" Zeroconf Detected Addresses "))
            try:
                v4_addrs = get_all_addresses()
                self.logger.info(f"  IPv4 addresses: {v4_addrs}")
            except Exception:
                self.logger.error("  Failed to get IPv4 addresses", exc_info=True)
            try:
                v6_addrs = get_all_addresses_v6()
                v6_formatted = []
                for addr in v6_addrs:
                    try:
                        v6_formatted.append(addr[0][0])
                    except (IndexError, TypeError):
                        v6_formatted.append(str(addr))
                self.logger.info(f"  IPv6 addresses ({len(v6_formatted)}): {v6_formatted}")
            except Exception:
                self.logger.error("  Failed to get IPv6 addresses", exc_info=True)

            ## ── Step 6: Socket local address resolution ──
            self.logger.info(u"{0:=^130}".format(" Socket Local Address Detection "))
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                    s.connect(('10.255.255.255', 80))
                    local_addr = s.getsockname()[0]
                    self.logger.info(f"  Detected local IPv4 address: {local_addr}")
                except Exception:
                    self.logger.warning("  Failed to detect local IPv4 address via socket", exc_info=True)
                finally:
                    s.close()
            except Exception:
                self.logger.error("  Failed to create socket for address detection", exc_info=True)

            ## ── Step 7: Check IPv6 availability ──
            self.logger.info(u"{0:=^130}".format(" IPv6 Support Check "))
            has_ipv6 = socket.has_ipv6
            self.logger.info(f"  socket.has_ipv6: {has_ipv6}")
            if has_ipv6:
                self.logger.info("  IPv6 is available on this system (but the HAP server is IPv4-only).")
            else:
                self.logger.info("  IPv6 is NOT available on this system.")

            ## ── Step 8: mDNS port 5353 check ──
            self.logger.info(u"{0:=^130}".format(" mDNS Port 5353 Check "))
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except AttributeError:
                    pass
                try:
                    s.bind(('', 5353))
                    self.logger.info("  Port 5353 (mDNS): Successfully bound — port is available.")
                except OSError as e:
                    self.logger.info(f"  Port 5353 (mDNS): Already in use (expected if mDNSResponder is running). Error: {e}")
                finally:
                    s.close()
            except Exception:
                self.logger.error("  Failed to check mDNS port 5353", exc_info=True)

            ## ── Step 9: Zeroconf service browse for _hap._tcp ──
            self.logger.info(u"{0:=^130}".format(" Zeroconf: Browse _hap._tcp.local. Services "))
            try:
                discovered_services = []

                def on_service_state_change(zeroconf, service_type, name, state_change):
                    discovered_services.append((name, state_change))

                zc = Zeroconf(ip_version=self.select_ip_version)
                from zeroconf import ServiceBrowser, ServiceStateChange, ServiceInfo
                browser = ServiceBrowser(zc, "_hap._tcp.local.", handlers=[on_service_state_change])
                t.sleep(5)  # allow time for service discovery
                browser.cancel()

                # Collect driver MACs for identifying our own bridges
                our_macs = set()
                for driver in self.driver_multiple:
                    try:
                        our_macs.add(driver.state.mac)
                    except Exception:
                        pass

                if discovered_services:
                    # Deduplicate by service name (browsers may fire multiple events)
                    seen_names = set()
                    unique_services = []
                    for svc_name, svc_state in discovered_services:
                        if svc_name not in seen_names:
                            seen_names.add(svc_name)
                            unique_services.append((svc_name, svc_state))

                    self.logger.info(f"  Found {len(unique_services)} unique HAP service(s) ({len(discovered_services)} total events):")
                    for svc_name, svc_state in unique_services:
                        try:
                            info = ServiceInfo("_hap._tcp.local.", svc_name)
                            if info.request(zc, 3000):
                                addresses = []
                                for addr in info.addresses:
                                    try:
                                        if len(addr) == 4:
                                            addresses.append(socket.inet_ntoa(addr))
                                        elif len(addr) == 16:
                                            addresses.append(socket.inet_ntop(socket.AF_INET6, addr))
                                        else:
                                            addresses.append(f"<unknown {len(addr)} bytes>")
                                    except Exception:
                                        addresses.append(f"<error decoding {len(addr)} bytes>")
                                props = {k.decode() if isinstance(k, bytes) else k: v.decode() if isinstance(v, bytes) else v for k, v in info.properties.items()}
                                svc_mac = props.get("id", "")
                                is_ours = " ** THIS PLUGIN **" if svc_mac in our_macs else ""
                                paired_status = "paired" if props.get("sf") == "0" else "UNPAIRED"
                                self.logger.info(f"    {svc_state.name:>8}: {svc_name}{is_ours}")
                                self.logger.info(f"      addresses={addresses}  port={info.port}  server={info.server}  [{paired_status}]")
                                self.logger.info(f"      properties={props}")
                            else:
                                self.logger.warning(f"    {svc_state.name:>8}: {svc_name}")
                                self.logger.warning(f"      Could not resolve service info for: {svc_name}")
                        except Exception:
                            self.logger.debug(f"      Error resolving service: {svc_name}", exc_info=True)
                else:
                    self.logger.warning("  No HAP (_hap._tcp) services discovered on the local network.")
                    self.logger.warning("  This may indicate mDNS is not functioning correctly, or no bridges are running.")

                zc.close()
            except Exception:
                self.logger.error("  Failed to browse for _hap._tcp services", exc_info=True)

            ## ── Step 10: Terminal Diagnostic Commands ──
            self.logger.info(u"{0:=^130}".format(" Terminal Diagnostic Commands "))
            self.logger.info("  (Note: dns-sd is a continuous browse command; timeout is expected)")
            self._mdns_run_command("dns-sd -B _hap._tcp local.", ["/usr/bin/dns-sd", "-B", "_hap._tcp", "local."], timeout=6)
            self._mdns_run_command("scutil --dns (DNS Configuration)", ["/usr/sbin/scutil", "--dns"], timeout=5)
            self._mdns_run_command("ifconfig (Network Interfaces)", ["/sbin/ifconfig"], timeout=5)
            self._mdns_run_command("networksetup -listallhardwareports", ["/usr/sbin/networksetup", "-listallhardwareports"], timeout=5)
            self._mdns_run_command("Check firewall status (socketfilterfw)", ["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate"], timeout=5)
            # Note: lsof -i UDP:5353 is omitted because it requires root to show useful output.

            ## ── Step 11: mDNSResponder Deep Diagnostics ──
            self.logger.info(u"{0:=^130}".format(" mDNSResponder Diagnostics "))

            # 11a: Is mDNSResponder running?
            self._mdns_run_command("Check mDNSResponder process", ["/usr/bin/pgrep", "-l", "mDNSResponder"], timeout=5)

            # 11b: Detailed process info (PID, CPU, memory, elapsed time)
            self._mdns_run_command(
                "mDNSResponder process details (ps)",
                ["/bin/ps", "-eo", "pid,ppid,%cpu,%mem,etime,command"],
                timeout=5,
                grep_filter="mDNSResponder"
            )

            # 11c: Also check mDNSResponderHelper (assists with port registration)
            self._mdns_run_command(
                "mDNSResponderHelper process",
                ["/usr/bin/pgrep", "-l", "mDNSResponderHelper"],
                timeout=5
            )

            # Note: launchctl list/print for com.apple.mDNSResponder are omitted
            # because they require root privileges (mDNSResponder runs in the
            # system domain) and the plugin never runs as root.

            # 11d: Recent error/fault logs from mDNSResponder (last 2 minutes)
            self._mdns_run_command(
                "mDNSResponder recent logs (last 2m, errors/faults)",
                ["/usr/bin/log", "show", "--predicate",
                 'process == "mDNSResponder" AND (messageType == error OR messageType == fault) AND NOT composedMessage CONTAINS "NSEC"',
                 "--last", "2m", "--style", "compact"],
                timeout=10
            )

            # 11e: Recent info-level logs (last 30s) — shows registrations, port binds, etc.
            self._mdns_run_command(
                "mDNSResponder recent logs (last 30s, all levels incl. info)",
                ["/usr/bin/log", "show", "--predicate",
                 'process == "mDNSResponder" AND NOT composedMessage CONTAINS "NSEC"',
                 "--last", "30s", "--style", "compact", "--info"],
                timeout=10
            )

            # 11f: Per-bridge service resolution via dns-sd
            self.logger.info("  --- Per-bridge dns-sd service lookup ---")
            for idx, driver in enumerate(self.driver_multiple):
                try:
                    svc_info = driver.mdns_service_info
                    if svc_info and svc_info.name:
                        svc_name = svc_info.name
                        self.logger.info(f"  Bridge[{idx}] service name: {svc_name}")
                        self._mdns_run_command(
                            f"dns-sd -L (resolve bridge[{idx}])",
                            ["/usr/bin/dns-sd", "-L", svc_name, "_hap._tcp", "local."],
                            timeout=4
                        )
                    else:
                        self.logger.info(f"  Bridge[{idx}]: no mdns_service_info available (bridge may not be started)")
                except Exception:
                    self.logger.info(f"  Bridge[{idx}]: unable to read mdns_service_info")

            # 11g: Multicast route — verify 224.0.0.251 (mDNS multicast) is routable
            self._mdns_run_command(
                "Multicast route for 224.0.0.251 (mDNS)",
                ["/sbin/route", "-n", "get", "224.0.0.251"],
                timeout=5
            )

            ## ── Step 12: Summary and recommendations ──
            self.logger.info(u"{0:=^130}".format(" Recommendations "))
            self.logger.info("1. IPVersion.V4Only is strongly recommended since the HAP server is IPv4-only.")
            self.logger.info("2. If bridges are not appearing in Home app, check that mDNSResponder is running (pgrep output above).")
            self.logger.info("   - If mDNSResponder shows high CPU/memory or very short uptime, it may be crash-looping.")
            self.logger.info("   - Try restarting it in Terminal: sudo killall mDNSResponder  (macOS auto-restarts it within seconds)")
            self.logger.info("3. If per-bridge dns-sd lookups fail to resolve, the service is not registered in mDNSResponder.")
            self.logger.info("   - Restart the affected bridge or the entire plugin.")
            self.logger.info("4. If using a custom interface, ensure the IP address is correct and reachable.")
            self.logger.info("5. If the firewall is enabled, ensure HomeKit/Indigo are allowed through the firewall.")
            self.logger.info("6. Verify your bridges appear in the Zeroconf browse with ** THIS PLUGIN ** tag and show [paired].")
            self.logger.info("7. Copy and paste the above log output when reporting mDNS issues for faster troubleshooting.")

            ## ── Step 13: Manual Terminal commands (require sudo / root) ──
            self.logger.info(u"{0:=^130}".format(" Manual Terminal Commands (require sudo) "))
            self.logger.info("The following commands require root privileges and cannot be run by the plugin.")
            self.logger.info("Open Terminal.app and run them manually for deeper diagnostics:")
            self.logger.info("")
            self.logger.info("  sudo tcpdump -i en0 -n port 5353 -v")
            self.logger.info("      Capture live mDNS (port 5353) traffic on your network interface.")
            self.logger.info("      Look for _hap._tcp entries to confirm HAP announcements are being sent/received.")
            self.logger.info("      Optionally pipe through grep:  sudo tcpdump -i en0 -n port 5353 -v 2>&1 | grep -i hap")
            self.logger.info("      Press Ctrl-C to stop. Replace 'en0' with your active interface if different.")
            self.logger.info("")
            self.logger.info("  sudo lsof -i UDP:5353")
            self.logger.info("      Show all processes with open UDP sockets on port 5353 (mDNS).")
            self.logger.info("      Helps identify if mDNSResponder or another process is bound to the mDNS port.")
            self.logger.info("")
            self.logger.info("  sudo killall mDNSResponder")
            self.logger.info("      Restart mDNSResponder (macOS auto-restarts it within seconds).")
            self.logger.info("      Use if mDNSResponder appears stuck, crash-looping, or has high CPU usage.")
            self.logger.info("")
            self.logger.info("  sudo launchctl list com.apple.mDNSResponder")
            self.logger.info("      Check the launchd status of the mDNSResponder service.")
            self.logger.info("      Shows PID, exit status, and whether the service is loaded in the system domain.")
            self.logger.info("")
            self.logger.info("  sudo log stream --predicate 'process == \"mDNSResponder\"' --info --style compact")
            self.logger.info("      Stream live mDNSResponder system logs. Useful to see registration/deregistration events,")
            self.logger.info("      errors, and query activity in real time. Press Ctrl-C to stop.")

            self.logger.info(u"{0:=^190}".format(""))
            self.logger.info(u"{0:=^190}".format(" mDNS Troubleshooting Complete "))
            self.logger.info(u"{0:=^190}".format(""))


        except Exception:
            self.logger.error("mDNS Troubleshooting encountered an unexpected error", exc_info=True)

    def _mdns_run_command(self, description, command, timeout=5, grep_filter=None):
        """Helper to run a subprocess command and log its output for mDNS troubleshooting.

        Args:
            description: Human-readable description logged as a section header.
            command: Command list for subprocess.Popen.
            timeout: Max seconds to wait before killing the process.
            grep_filter: If set, only output lines containing this substring (case-insensitive).
        """
        try:
            self.logger.info(f"  --- {description} ---")
            p = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            try:
                stdout, stderr = p.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                p.kill()
                stdout, stderr = p.communicate()
                self.logger.info(f"  (command timed out after {timeout}s, partial output below)")
            if stdout and stdout.strip():
                lines = stdout.strip().splitlines()
                if grep_filter:
                    filter_lower = grep_filter.lower()
                    lines = [l for l in lines if filter_lower in l.lower()]
                if lines:
                    for line in lines:
                        self.logger.info(f"    {line}")
                else:
                    filter_msg = f" for filter: {grep_filter}" if grep_filter else ""
                    self.logger.info(f"    (no matching output{filter_msg})")
            else:
                self.logger.info(f"    (no output)")
            if stderr and stderr.strip():
                for line in stderr.strip().splitlines():
                    self.logger.warning(f"    {line}")
        except FileNotFoundError:
            self.logger.info(f"    Command not found: {command[0]} (may not be available on this system)")
        except Exception:
            self.logger.error(f"    Failed to run: {description}", exc_info=True)

    def Menu_network_troubleshoot(self, *args, **kwargs):
        """Standalone Network Troubleshooting function callable from the plugin menu.
        Checks Apple Local Network Access permission, general network reachability,
        and logs diagnostic results."""
        try:
            import socket
            import struct

            self.logger.info(u"{0:=^190}".format(""))
            self.logger.info(u"{0:=^190}".format(" Network Troubleshooting "))
            self.logger.info(u"{0:=^190}".format(""))

            ## ── Step 1: System information ──
            self.logger.info(u"{0:=^130}".format(" System Information "))
            self.logger.info(f"  macOS version:   {platform.mac_ver()[0] or platform.platform()}")
            self.logger.info(f"  Python version:  {sys.version}")
            self.logger.info(f"  Architecture:    {platform.machine()}")

            ## ── Step 2: Apple Local Network Access Check ──
            ## Starting with macOS Sequoia 15.x, Apple requires explicit Local Network Access
            ## permission for each application/plugin. If this is not enabled in
            ## System Settings > Privacy & Security > Local Network, then mDNS advertisement
            ## will silently fail, preventing HomeKit discovery.
            self.logger.info(u"{0:=^130}".format(" Apple Local Network Access Check "))
            self.logger.info("  macOS Sequoia (15.x+) requires Local Network Access for plugins to use mDNS.")
            self.logger.info("  If this is not enabled, HomeKit bridges will NOT be discoverable.")

            local_network_ok = False

            # First, determine the local non-loopback IP to use for testing.
            # Prefer the plugin's configured HAPServeripaddress, otherwise auto-detect.
            self.logger.info("  --- Detecting local network interface ---")
            test_ip = None
            if self.HAPServeripaddress and self.HAPServeripaddress not in ("127.0.0.1", "0.0.0.0", ""):
                test_ip = self.HAPServeripaddress
                self.logger.info(f"  Using plugin configured server IP: {test_ip}")
            else:
                # Auto-detect by routing to an external address (UDP connect does not send data)
                try:
                    detect_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    detect_sock.settimeout(2)
                    try:
                        detect_sock.connect(("8.8.8.8", 80))
                        detected_ip = detect_sock.getsockname()[0]
                        if detected_ip and detected_ip != "127.0.0.1":
                            test_ip = detected_ip
                            self.logger.info(f"  Auto-detected local IP: {test_ip}")
                        else:
                            self.logger.warning(f"  ⚠️ Auto-detected IP is loopback ({detected_ip}). No real network interface found.")
                    except OSError as detect_err:
                        self.logger.warning(f"  ⚠️ Could not auto-detect local IP: {detect_err}")
                    finally:
                        detect_sock.close()
                except Exception:
                    self.logger.warning("  ⚠️ Failed to create detection socket.", exc_info=True)

            # Test 1: Multicast send test — the DEFINITIVE Local Network Access test.
            # This replicates the exact failure mode seen when LNA is blocked:
            #   socket → IP_MULTICAST_IF (bind to real interface) → sendto(mDNS group)
            # If LNA is blocked, sendto() will fail. Binding to a specific non-loopback
            # interface prevents the test from passing via loopback.
            self.logger.info("  --- Test: mDNS Multicast Send (definitive LNA test) ---")
            if test_ip:
                try:
                    MDNS_GROUP = "224.0.0.251"
                    MDNS_PORT = 5353
                    mc_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    mc_sock.settimeout(3)
                    try:
                        # Bind multicast output to the specific non-loopback interface
                        mc_sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(test_ip))
                        mc_sock.sendto(b"HKLS-LNA-test", (MDNS_GROUP, MDNS_PORT))
                        self.logger.info(f"  ✅ Successfully sent multicast packet to {MDNS_GROUP}:{MDNS_PORT} via {test_ip}")
                        self.logger.info("     Local Network Access is ENABLED.")
                        local_network_ok = True
                    except OSError as send_err:
                        self.logger.warning(f"  ❌ Multicast send FAILED via {test_ip}: {send_err}")
                        self.logger.warning("     This is a strong indicator that Apple Local Network Access is BLOCKED.")
                        self.logger.warning("     Enable it in: System Settings > Privacy & Security > Local Network")
                    finally:
                        mc_sock.close()
                except Exception:
                    self.logger.warning("  ⚠️ Multicast send test encountered an error.", exc_info=True)
            else:
                self.logger.warning("  ⚠️ No non-loopback IP available — cannot perform multicast send test.")
                self.logger.warning("     This likely means there is no active network connection.")

            # Test 2: mDNS multicast group join (supplementary check).
            # Note: When port 5353 is already in use (EADDRINUSE), the bind fails before
            # we can test the multicast join, so EADDRINUSE is inconclusive for LNA status.
            self.logger.info("  --- Test: mDNS Multicast Group Join ---")
            try:
                MDNS_GROUP = "224.0.0.251"
                MDNS_PORT = 5353
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except AttributeError:
                    pass
                sock.settimeout(3)
                try:
                    sock.bind(("", MDNS_PORT))
                    # Join the mDNS multicast group
                    mreq = struct.pack("4sL", socket.inet_aton(MDNS_GROUP), socket.INADDR_ANY)
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
                    self.logger.info(f"  ✅ Successfully joined mDNS multicast group {MDNS_GROUP}:{MDNS_PORT}")
                except OSError as bind_err:
                    if bind_err.errno in (48, 98):  # EADDRINUSE on macOS(48) / Linux(98)
                        self.logger.info(f"  ℹ️ Port {MDNS_PORT} already in use (expected — mDNSResponder is running).")
                        self.logger.info("     EADDRINUSE is normal but inconclusive for LNA — see multicast send test above.")
                    else:
                        self.logger.warning(f"  ⚠️ Failed to bind mDNS multicast socket: {bind_err}")
                finally:
                    sock.close()
            except Exception:
                self.logger.warning("  ⚠️ mDNS multicast group join test failed.", exc_info=True)

            # Test 3: Outbound UDP connectivity — check if we reach a real interface or just loopback.
            self.logger.info("  --- Test: Outbound UDP Connectivity ---")
            try:
                udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                udp_sock.settimeout(2)
                try:
                    udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                    udp_sock.connect(("10.255.255.255", 80))
                    local_ip = udp_sock.getsockname()[0]
                    if local_ip == "127.0.0.1":
                        self.logger.warning(f"  ⚠️ Outbound UDP routed to loopback ({local_ip}) — no real network interface active.")
                    else:
                        self.logger.info(f"  ✅ Outbound UDP connectivity OK. Local IP: {local_ip}")
                except OSError as udp_err:
                    self.logger.warning(f"  ⚠️ Outbound UDP connectivity failed: {udp_err}")
                    self.logger.warning("     This may indicate no active network interface or Local Network Access is blocked.")
                finally:
                    udp_sock.close()
            except Exception:
                self.logger.warning("  ⚠️ Unable to create UDP socket for connectivity test.", exc_info=True)

            # Test 4: Local gateway reachability (supplementary check)
            self.logger.info("  --- Test: Local Gateway Reachability ---")
            try:
                gw_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                gw_sock.settimeout(2)
                try:
                    gw_sock.connect(("8.8.8.8", 80))
                    local_ip = gw_sock.getsockname()[0]
                finally:
                    gw_sock.close()
                if local_ip == "127.0.0.1":
                    self.logger.warning("  ⚠️ Route detection returned loopback — skipping gateway check.")
                else:
                    parts = local_ip.split(".")
                    if len(parts) == 4:
                        gateway_ip = f"{parts[0]}.{parts[1]}.{parts[2]}.1"
                        self.logger.info(f"  Derived likely gateway: {gateway_ip}")
                        gw_test = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                        gw_test.settimeout(2)
                        try:
                            result = gw_test.connect_ex((gateway_ip, 80))
                            if result == 0:
                                self.logger.info(f"  ✅ Gateway {gateway_ip}:80 is reachable.")
                            else:
                                self.logger.info(f"  ℹ️ Gateway {gateway_ip}:80 returned error code {result} (port may be closed, but host may still be reachable).")
                        except OSError as gw_err:
                            self.logger.info(f"  ℹ️ Gateway {gateway_ip} connectivity test: {gw_err}")
                        finally:
                            gw_test.close()
                    else:
                        self.logger.info(f"  ℹ️ Could not derive gateway from local IP: {local_ip}")
            except Exception:
                self.logger.warning("  ⚠️ Local gateway reachability test failed.", exc_info=True)

            ## ── Step 3: Check macOS firewall status ──
            self.logger.info(u"{0:=^130}".format(" Firewall Status "))
            self._mdns_run_command(
                "Check firewall status (socketfilterfw)",
                ["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate"],
                timeout=5
            )
            self._mdns_run_command(
                "Check firewall stealth mode",
                ["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getstealthmode"],
                timeout=5
            )
            self._mdns_run_command(
                "Check firewall block-all setting",
                ["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getblockall"],
                timeout=5
            )

            ## ── Step 4: Check Indigo-specific network configuration ──
            self.logger.info(u"{0:=^130}".format(" Plugin Network Configuration "))
            self.logger.info(f"  HKLS Advertised IP address: {self.HAPAdvertised_ipaddress}")
            self.logger.info(f"  HKLS Server IP address:     {self.HAPServeripaddress}")
            self.logger.info(f"  Selected IP version:        {self.select_ip_version}")
            if isinstance(self.select_interfaces, list):
                self.logger.info(f"  Select interfaces:          {self.select_interfaces}")
            else:
                self.logger.info(f"  Select interfaces:          {self.select_interfaces if self.select_interfaces != InterfaceChoice.All else 'All (default)'}")
            self.logger.info(f"  Starting port number:       {self.startingPortNumber}")
            self.logger.info(f"  Active drivers:             {len(self.driver_multiple)}")
            self.logger.info(f"  Active bridges:             {len(self.bridge_multiple)}")

            ## ── Step 5: Port availability check for bridge ports ──
            self.logger.info(u"{0:=^130}".format(" Bridge Port Checks "))
            for idx, driver in enumerate(self.driver_multiple):
                try:
                    port = driver.state.port
                    addr = driver.state.address
                    self.logger.info(f"  Bridge[{idx}]: port={port}, address={addr}")
                    test_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    test_sock.settimeout(2)
                    try:
                        result = test_sock.connect_ex((addr or "127.0.0.1", port))
                        if result == 0:
                            self.logger.info(f"    ✅ Port {port} is accepting connections.")
                        else:
                            self.logger.warning(f"    ⚠️ Port {port} is not accepting connections (connect_ex returned {result}).")
                    finally:
                        test_sock.close()
                except Exception:
                    self.logger.info(f"  Bridge[{idx}]: unable to check port (driver state unavailable)")

            ## ── Step 6: DNS resolution check ──
            self.logger.info(u"{0:=^130}".format(" DNS Resolution Check "))
            for hostname in ["apple.com", "github.com"]:
                try:
                    addrs = socket.getaddrinfo(hostname, None)
                    ips = list(set(a[4][0] for a in addrs))
                    self.logger.info(f"  {hostname} resolves to: {ips}")
                except socket.gaierror as e:
                    self.logger.info(f"  {hostname} resolution failed: {e}")

            ## ── Step 7: Summary and recommendations ──
            self.logger.info(u"{0:=^130}".format(" Recommendations "))
            if local_network_ok:
                self.logger.info("  ✅ Local Network Access appears to be working (multicast send test passed).")
            else:
                self.logger.warning("  ⚠️ Local Network Access may be BLOCKED.")
                self.logger.warning("     The multicast send test (the definitive LNA check) did NOT pass.")
                self.logger.warning("     This is the most common cause of HomeKit bridges not being discoverable.")

            self.logger.info("")
            self.logger.info("  To check/enable Local Network Access on macOS Sequoia (15.x+):")
            self.logger.info("    1. Open System Settings > Privacy & Security > Local Network")
            self.logger.info("    2. Find 'IndigoPluginHost3' (and the Indigo Server application) in the list")
            self.logger.info("    3. Ensure the toggle is ENABLED")
            self.logger.info("    4. If it is not listed, try restarting the plugin — macOS should prompt for permission")
            self.logger.info("")
            self.logger.info("  If Local Network Access is blocked, mDNS service advertisement will silently fail")
            self.logger.info("  and HomeKit bridges will not be discoverable in the Home app.")
            self.logger.info("")
            self.logger.info("  Additional tips:")
            self.logger.info("    - If the firewall is enabled, ensure IndigoServer/IndigoPluginHost3 is allowed.")
            self.logger.info("    - If Stealth Mode is on, incoming mDNS responses may be blocked.")
            self.logger.info("    - Verify bridge ports are accessible (see port checks above).")
            self.logger.info("    - Copy and paste the above output when reporting network issues.")

            self.logger.info(u"{0:=^190}".format(""))
            self.logger.info(u"{0:=^190}".format(" Network Troubleshooting Complete "))
            self.logger.info(u"{0:=^190}".format(""))

        except Exception:
            self.logger.error("Network Troubleshooting encountered an unexpected error", exc_info=True)

