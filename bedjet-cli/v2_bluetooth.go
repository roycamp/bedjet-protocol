// BedJet V2 BLE communication and protocol helpers.
//
// BedJet V2 Protocol Notes (verified via iOS PacketLogger 2026-01-30):
//   - All commands use format: 58 XX YY ZZ [checksum]
//   - Checksum: 0xFF - (sum of all preceding bytes & 0xFF)
//   - Mode commands (58 02 01 XX) are TOGGLES, not direct sets
//   - Temperature encoding: temp_byte = fahrenheit × 0.75
//   - Fan encoding: step × 5 = percent (all modes)
//   - Timer format: 58 07 0E [MODE] [FAN] [BYTE5] [HOURS] [MINS] 00 [CHK]
//   - BYTE5 in extended commands: temp_byte + 0x80
//   - Status packets: 14 bytes starting with 59 0b
//   - Status byte 3: temp (bits 0-6) + LED flag (bit 7, inverted: 1=OFF)
//   - Status byte 8: mute flag (bit 7, inverted: 1=muted)
package main

import (
	"fmt"
	"strings"
	"sync"
	"time"

	"tinygo.org/x/bluetooth"
)

// BedJet V2 BLE UUIDs - ISSC Transparent UART service
var (
	// Service UUID for ISSC Transparent UART: 49535343-fe7d-4ae5-8fa9-9fafd205e455
	ServiceUUID = bluetooth.NewUUID([16]byte{
		0x49, 0x53, 0x53, 0x43, 0xfe, 0x7d, 0x4a, 0xe5,
		0x8f, 0xa9, 0x9f, 0xaf, 0xd2, 0x05, 0xe4, 0x55,
	})

	// RX UUID - Write to device (commands go here): 49535343-8841-43f4-a8d4-ecbe34729bb3
	RxUUID = bluetooth.NewUUID([16]byte{
		0x49, 0x53, 0x53, 0x43, 0x88, 0x41, 0x43, 0xf4,
		0xa8, 0xd4, 0xec, 0xbe, 0x34, 0x72, 0x9b, 0xb3,
	})

	// TX UUID - Notifications from device (status packets): 49535343-1e4d-4bd9-ba61-23c647249616
	TxUUID = bluetooth.NewUUID([16]byte{
		0x49, 0x53, 0x53, 0x43, 0x1e, 0x4d, 0x4b, 0xd9,
		0xba, 0x61, 0x23, 0xc6, 0x47, 0x24, 0x96, 0x16,
	})
)

// BedJet command bytes
const (
	CmdPrefix     = 0x58
	StatusPrefix1 = 0x59
	StatusPrefix2 = 0x0b
)

// Mode constants - these are the values seen in status byte 5
// Note: Command toggle values differ from status values for some modes
type Mode byte

const (
	ModeOff   Mode = 0x00 // Device is off
	ModeTurbo Mode = 0x01 // TURBO mode

	// HEAT mode uses multiple values (0x02, 0x03, 0x04) for different states
	ModeHeat1 Mode = 0x02 // HEAT state 1
	ModeHeat2 Mode = 0x03 // HEAT state 2 (maintaining temp)
	ModeHeat3 Mode = 0x04 // HEAT state 3

	// COOL mode command value (status byte5 carries timer nibble; use byte4 to detect COOL)
	ModeCool Mode = 0x03 // Note: This is command value, not status value

	// Transitional mode values
	ModeTrans1 Mode = 0x05 // Transitional
	ModeTrans2 Mode = 0x09 // Transitional during mode changes
	ModeTrans3 Mode = 0x0A // Transitional during mode changes
)

// Aliases for backwards compatibility
const (
	ModeHeat       = ModeHeat3 // Default HEAT mode constant
	ModeHeatWarmup = ModeHeat1 // Alias
)

// IsCoolMode checks if it's COOL mode by examining the fan byte (byte4)
// COOL mode: byte4 encodes fan percentage (97-116 → 5-100%)
// HEAT mode: byte4 encodes fan percentage (65-84 → 5-100%) with different offset
// These ranges don't overlap, so byte4 is the reliable discriminator.
func IsCoolMode(modeByte byte, fanByte byte) bool {
	// COOL mode: fanByte encodes fan percentage in range 97-116
	// Formula: fan_percent = (fanByte - 96) * 5
	return fanByte >= 97 && fanByte <= 116
}

// IsCoolModeByte checks only the mode byte (for backwards compatibility)
func IsCoolModeByte(modeByte byte) bool {
	return modeByte >= 0x90 && modeByte <= 0xAF
}

// IsHeatMode returns true if the device is in HEAT mode based on fan encoding.
// HEAT mode byte4: encodes fan percentage (65-84 → 5-100%)
func IsHeatMode(modeByte byte, fanByte byte) bool {
	// HEAT mode: byte4 encodes fan with offset 64 (range 65-84 for 5-100%)
	// This doesn't overlap with COOL's fan encoding (97-116)
	if fanByte >= 65 && fanByte <= 84 {
		return true
	}
	return false
}

// IsHeatModeByte checks only the mode byte (legacy HEAT detection)
func IsHeatModeByte(modeByte byte) bool {
	return modeByte >= 0x02 && modeByte <= 0x04
}

// String returns the human-readable name of the mode
// Note: For accurate HEAT vs COOL detection with long timers, use GetModeString()
func (m Mode) String() string {
	switch m {
	case ModeOff:
		return "OFF"
	case ModeTurbo:
		return "TURBO"
	case ModeTrans1, ModeTrans2, ModeTrans3:
		return "TRANSITIONING"
	default:
		// For 0x02-0x04 or 0x90-0xAF, need fan byte to distinguish
		if IsHeatModeByte(byte(m)) {
			return "HEAT"
		}
		if IsCoolModeByte(byte(m)) {
			return "HEAT/COOL" // Ambiguous without fan byte
		}
		return fmt.Sprintf("UNKNOWN(0x%02x)", byte(m))
	}
}

// GetModeString returns the mode name using both mode and fan bytes for accuracy
func GetModeString(modeByte, fanByte byte) string {
	// Fan byte ranges are the most reliable discriminator for long timers.
	if IsTurboMode(modeByte, fanByte) {
		return "TURBO"
	}
	if IsHeatMode(modeByte, fanByte) {
		return "HEAT"
	}
	if IsCoolMode(modeByte, fanByte) {
		return "COOL"
	}
	if modeByte == 0x00 {
		return "OFF"
	}
	if modeByte == 0x05 || modeByte == 0x09 || modeByte == 0x0A {
		return "TRANSITIONING"
	}
	return fmt.Sprintf("UNKNOWN(0x%02x)", modeByte)
}

// IsTurboMode returns true if the device is in TURBO mode.
// Fan byte ranges take precedence because byte5 carries timer data in long timers.
// Some packets show modeByte 0x02-0x04 while in TURBO when fanByte is out of HEAT/COOL ranges.
func IsTurboMode(modeByte byte, fanByte byte) bool {
	if IsHeatMode(modeByte, fanByte) || IsCoolMode(modeByte, fanByte) {
		return false
	}
	if IsTurboFanByte(fanByte) {
		return true
	}
	if modeByte == 0x01 {
		return true
	}
	if modeByte >= 0x02 && modeByte <= 0x04 {
		return true
	}
	return false
}

// IsTurboFanByte returns true if the fan byte matches TURBO fan encoding.
// Observed mapping: 0x21-0x34 => 5%-100% in 5% steps (fan% = (byte4 - 0x20) * 5)
func IsTurboFanByte(fanByte byte) bool {
	return fanByte >= 0x21 && fanByte <= 0x34
}

// TurboFanPercent decodes TURBO fan percent from the fan byte.
func TurboFanPercent(fanByte byte) (int, bool) {
	if !IsTurboFanByte(fanByte) {
		return 0, false
	}
	return int(fanByte-0x20) * 5, true
}

// decodeLongTimerSeconds decodes long timers where byte5/byte6 carry hours + Q6 minutes.
// Format: high nibble of byte5 = hours, low 12 bits = minutes * 64.
func decodeLongTimerSeconds(timerHigh, timerLow byte) int {
	hours := int(timerHigh >> 4)
	subRaw := (int(timerHigh&0x0F) << 8) | int(timerLow)
	subSecs := (subRaw*60 + 32) / 64
	return hours*3600 + subSecs
}

type fanLimit struct {
	minFan  int
	minutes int
}

// heatAutoShutoffLimits maps HEAT target temp (F) to max runtime by fan %.
// Values extracted from app UI screenshots (bedjet-cli/tools/pics/IMG_2216-IMG_2228).
var heatAutoShutoffLimits = map[int][]fanLimit{
	93:  {{minFan: 80, minutes: 4 * 60}, {minFan: 10, minutes: 12 * 60}},
	94:  {{minFan: 70, minutes: 4 * 60}, {minFan: 10, minutes: 12 * 60}},
	95:  {{minFan: 60, minutes: 4 * 60}, {minFan: 10, minutes: 12 * 60}},
	96:  {{minFan: 60, minutes: 4 * 60}, {minFan: 10, minutes: 12 * 60}},
	97:  {{minFan: 50, minutes: 4 * 60}, {minFan: 30, minutes: 6 * 60}, {minFan: 10, minutes: 12 * 60}},
	98:  {{minFan: 50, minutes: 4 * 60}, {minFan: 30, minutes: 6 * 60}, {minFan: 10, minutes: 12 * 60}},
	99:  {{minFan: 60, minutes: 2 * 60}, {minFan: 40, minutes: 4 * 60}, {minFan: 10, minutes: 6 * 60}},
	100: {{minFan: 60, minutes: 2 * 60}, {minFan: 40, minutes: 4 * 60}, {minFan: 10, minutes: 6 * 60}},
	101: {{minFan: 60, minutes: 1 * 60}, {minFan: 40, minutes: 2 * 60}, {minFan: 30, minutes: 4 * 60}, {minFan: 10, minutes: 6 * 60}},
	102: {{minFan: 50, minutes: 1 * 60}, {minFan: 40, minutes: 2 * 60}, {minFan: 30, minutes: 4 * 60}, {minFan: 10, minutes: 6 * 60}},
	103: {{minFan: 50, minutes: 1 * 60}, {minFan: 40, minutes: 2 * 60}, {minFan: 30, minutes: 4 * 60}, {minFan: 10, minutes: 6 * 60}},
	104: {{minFan: 50, minutes: 1 * 60}, {minFan: 30, minutes: 2 * 60}, {minFan: 10, minutes: 4 * 60}},
}

// maxHeatRunMinutes returns the max allowed runtime (minutes) for HEAT mode.
// For temps <= 92F, the app allows 12h at all fan speeds. Temps >= 104F use the 104F table.
func maxHeatRunMinutes(tempF int, fanPercent int) (int, bool) {
	if fanPercent < 10 {
		fanPercent = 10
	}
	if tempF <= 92 {
		return 12 * 60, true
	}
	if tempF >= 104 {
		tempF = 104
	}
	limits, ok := heatAutoShutoffLimits[tempF]
	if !ok {
		return 0, false
	}
	for _, limit := range limits {
		if fanPercent >= limit.minFan {
			return limit.minutes, true
		}
	}
	return 0, false
}

// calculateChecksum computes the BedJet V2 checksum for a command
// Formula: 0xFF - (sum of all bytes & 0xFF)
func calculateChecksum(data []byte) byte {
	var sum byte
	for _, b := range data {
		sum += b
	}
	return 0xFF - sum
}

// makeCommand creates a command with the proper checksum appended
func makeCommand(bytes ...byte) []byte {
	cmd := make([]byte, len(bytes)+1)
	copy(cmd, bytes)
	cmd[len(bytes)] = calculateChecksum(bytes)
	return cmd
}

// Commands - All with proper checksums
// NOTE: Mode commands (TURBO, HEAT, COOL) are TOGGLES - they toggle the mode on/off
var (
	// Init command: 58 01 0b -> checksum = 0xFF - (0x58+0x01+0x0b) = 0xFF - 0x64 = 0x9b
	CmdInit = makeCommand(0x58, 0x01, 0x0b)

	// Mode TOGGLE commands (58 02 01 XX)
	// TURBO toggle: 58 02 01 01 -> checksum = 0xFF - (0x58+0x02+0x01+0x01) = 0xFF - 0x5c = 0xa3
	CmdModeTurbo = makeCommand(0x58, 0x02, 0x01, 0x01)

	// HEAT toggle: 58 02 01 02 -> checksum = 0xFF - (0x58+0x02+0x01+0x02) = 0xFF - 0x5d = 0xa2
	CmdModeHeat = makeCommand(0x58, 0x02, 0x01, 0x02)

	// COOL toggle: 58 02 01 03 -> checksum = 0xFF - (0x58+0x02+0x01+0x03) = 0xFF - 0x5e = 0xa1
	CmdModeCool = makeCommand(0x58, 0x02, 0x01, 0x03)

	// Fan speed adjustment commands
	// Fan UP (+5%): 58 02 01 04 -> checksum = 0xFF - 0x5f = 0xa0
	CmdFanUp = makeCommand(0x58, 0x02, 0x01, 0x04)

	// Fan DOWN (-5%): 58 02 01 05 -> checksum = 0xFF - 0x60 = 0x9f
	CmdFanDown = makeCommand(0x58, 0x02, 0x01, 0x05)
)

// Settings commands (58 02 11 XX)
// These control beeps and LEDs
var (
	// Beeps ON, LEDs ON (default): 58 02 11 00 -> checksum = 0xFF - 0x6b = 0x94
	CmdSettingsDefault = makeCommand(0x58, 0x02, 0x11, 0x00)

	// Silence beeps: 58 02 11 01 -> checksum = 0xFF - 0x6c = 0x93
	CmdSettingsSilence = makeCommand(0x58, 0x02, 0x11, 0x01)

	// Disable LEDs: 58 02 11 02 -> checksum = 0xFF - 0x6d = 0x92
	CmdSettingsNoLEDs = makeCommand(0x58, 0x02, 0x11, 0x02)

	// Both beeps and LEDs off: 58 02 11 03 -> checksum = 0xFF - 0x6e = 0x91
	CmdSettingsQuiet = makeCommand(0x58, 0x02, 0x11, 0x03)
)

// SettingsFlags represents the beep/LED settings
type SettingsFlags byte

const (
	SettingsDefault SettingsFlags = 0x00 // Beeps ON, LEDs ON
	SettingsSilence SettingsFlags = 0x01 // Beeps OFF, LEDs ON
	SettingsNoLEDs  SettingsFlags = 0x02 // Beeps ON, LEDs OFF
	SettingsQuiet   SettingsFlags = 0x03 // Beeps OFF, LEDs OFF
)

// MakeTempCommand creates a command to set the temperature in Fahrenheit
// Encoding formula (verified 2026-01-31): temp_byte = (fahrenheit - 32) / 0.9
// This is the inverse of the STATUS decoding: temp_f = byte × 0.9 + 32
// Valid range (app): 72°F - 104°F
func MakeTempCommand(tempF int) []byte {
	tempValue := byte((float64(tempF) - 32.0) / 0.9)
	return makeCommand(0x58, 0x02, 0x07, tempValue)
}

// MakeTempCommandCelsius creates a command to set temperature in Celsius
func MakeTempCommandCelsius(tempC float64) []byte {
	// Convert to Fahrenheit first, then use standard encoding
	tempF := tempC*9.0/5.0 + 32.0
	tempValue := byte((tempF - 32.0) / 0.9)
	return makeCommand(0x58, 0x02, 0x07, tempValue)
}

// TempToByteV2 converts Fahrenheit to temp_byte for extended commands (BYTE5)
// BYTE5 uses a different encoding: temp_byte = F × 0.75
// Note: This is different from the SET_TEMP command encoding!
func TempToByteV2(tempF int) byte {
	return byte(float64(tempF) * 0.75)
}

// ByteToTempV2 converts temp_byte back to Fahrenheit (for BYTE5 decoding)
// F = temp_byte / 0.75 = temp_byte × 4/3
func ByteToTempV2(tempByte byte) float64 {
	return float64(tempByte) * 4.0 / 3.0
}

// MakeSettingsCommand creates a settings command
func MakeSettingsCommand(settings SettingsFlags) []byte {
	return makeCommand(0x58, 0x02, 0x11, byte(settings))
}

// MakeFanCommandHeat creates a direct fan speed command for HEAT mode
// Fan speed is 5-100% in 5% steps
// Uses default timer of 19m - prefer MakeFanCommandHeatFull to preserve timer
func MakeFanCommandHeat(percent int) []byte {
	return MakeFanCommandHeatFull(percent, 72, 0, 19)
}

// MakeFanCommandHeatWithTemp creates a HEAT mode fan command with specific temp
// Uses default timer of 19m - prefer MakeFanCommandHeatFull to preserve timer
func MakeFanCommandHeatWithTemp(percent int, tempF int) []byte {
	return MakeFanCommandHeatFull(percent, tempF, 0, 19)
}

// MakeFanCommandHeatFull creates a HEAT mode command with fan, temp, and timer
// Command format: 58 07 0E 02 [STEP] [BYTE5] [HOURS] [MINUTES] [BYTE8] [CHECKSUM]
func MakeFanCommandHeatFull(percent int, tempF int, hours int, minutes int) []byte {
	if percent < 5 {
		percent = 5
	}
	if percent > 100 {
		percent = 100
	}
	step := byte(percent / 5)
	byte5 := TempToByteV2(tempF) + 0x80
	return makeCommand(0x58, 0x07, 0x0e, 0x02, step, byte5, byte(hours), byte(minutes), 0x33)
}

// MakeFanCommandCool creates a direct fan speed command for COOL mode
// Fan speed is 5-100% in 5% steps
// Uses default timer of 10h - prefer MakeFanCommandCoolFull to preserve timer
func MakeFanCommandCool(percent int) []byte {
	return MakeFanCommandCoolFull(percent, 72, 10, 0)
}

// MakeFanCommandCoolWithTemp creates a COOL mode fan command with specific temp
// Uses default timer of 10h - prefer MakeFanCommandCoolFull to preserve timer
func MakeFanCommandCoolWithTemp(percent int, tempF int) []byte {
	return MakeFanCommandCoolFull(percent, tempF, 10, 0)
}

// MakeFanCommandCoolFull creates a COOL mode command with fan, temp, and timer
// Command format: 58 07 0E 03 [STEP] [BYTE5] [HOURS] [MINUTES] [BYTE8] [CHECKSUM]
func MakeFanCommandCoolFull(percent int, tempF int, hours int, minutes int) []byte {
	if percent < 5 {
		percent = 5
	}
	if percent > 100 {
		percent = 100
	}
	step := byte(percent / 5)
	byte5 := TempToByteV2(tempF) + 0x80
	return makeCommand(0x58, 0x07, 0x0e, 0x03, step, byte5, byte(hours), byte(minutes), 0x37)
}

// MakeFanCommandTurbo creates a direct fan speed command for TURBO mode
// Fan speed is 5-100% in 5% steps
// Uses default timer of 4m - prefer MakeFanCommandTurboFull to preserve timer
func MakeFanCommandTurbo(percent int) []byte {
	return MakeFanCommandTurboFull(percent, 72, 0, 4)
}

// MakeFanCommandTurboWithTemp creates a TURBO mode fan command with specific temp
// Uses default timer of 4m - prefer MakeFanCommandTurboFull to preserve timer
func MakeFanCommandTurboWithTemp(percent int, tempF int) []byte {
	return MakeFanCommandTurboFull(percent, tempF, 0, 4)
}

// MakeFanCommandTurboFull creates a TURBO mode command with fan, temp, and timer
// Command format: 58 07 0E 01 [STEP] [BYTE5] [HOURS] [MINUTES] [BYTE8] [CHECKSUM]
func MakeFanCommandTurboFull(percent int, tempF int, hours int, minutes int) []byte {
	if percent < 5 {
		percent = 5
	}
	if percent > 100 {
		percent = 100
	}
	step := byte(percent / 5)
	byte5 := TempToByteV2(tempF) + 0x80
	return makeCommand(0x58, 0x07, 0x0e, 0x01, step, byte5, byte(hours), byte(minutes), 0x27)
}

// MakeFanCommand creates a direct fan speed command (defaults to HEAT mode for compatibility)
// Deprecated: Use MakeFanCommandHeat, MakeFanCommandCool, or MakeFanCommandTurbo
func MakeFanCommand(percent int) []byte {
	return MakeFanCommandHeat(percent)
}

// MakeTimerCommand creates a timer command for the specified mode
// Command format (verified via iOS PacketLogger):
//
//	58 07 0E [MODE] [FAN_STEP] [BYTE5] [HOURS] [MINUTES] 00 [CHECKSUM]
//	MODE: 0x01=TURBO, 0x02=HEAT, 0x03=COOL
//	BYTE5 = temp_byte + 0x80
func MakeTimerCommand(mode byte, fanPercent int, tempF int, hours int, minutes int) []byte {
	step := byte(fanPercent / 5)
	if step < 1 {
		step = 1
	}
	if step > 20 {
		step = 20
	}
	byte5 := TempToByteV2(tempF) + 0x80
	return makeCommand(0x58, 0x07, 0x0e, mode, step, byte5, byte(hours), byte(minutes), 0x00)
}

// Status represents parsed BedJet status information
type Status struct {
	RawBytes    []byte
	ActualTempF float64 // Actual air temperature in Fahrenheit
	TargetTempF float64 // Target temperature (for HEAT mode)
	FanPercent  int     // Fan speed percentage (for COOL mode, calculated)
	FanRaw      byte    // Raw fan/byte4 value (for HEAT/TURBO modes)
	Mode        Mode    // Current operating mode
	TimeRemain  time.Duration
	IsCool      bool // True if in COOL mode
	Muted       bool // True if beep sounds are muted (byte 7 bit 0)
	LEDOff      bool // True if LEDs are disabled (byte 7 bit 1)
	ZoneHigh    bool // True if dual-zone switch is set to High (byte7 bit7)
	// Turbo allowance: byte11 appears to track turbo-used seconds (0-600).
	TurboAllowanceUsedSec int
	TurboAllowanceRemain  time.Duration
	TurboAllowanceValid   bool
}

// ParseStatus parses a 14-byte status packet from the BedJet V2
//
// Status packet format (14 bytes, starts with 0x59 0x0b):
//   - Byte 0: 0x59 (status prefix 1)
//   - Byte 1: 0x0b (status prefix 2)
//   - Byte 2: Unknown/varies
//   - Byte 3: Actual air temp (lower 7 bits) + LED flag (bit 7)
//   - Byte 4: Mode-dependent (fan level in all modes, formula varies)
//   - Byte 5: Mode / timer nibble (see mode detection notes)
//   - Byte 6: Timer low byte
//   - Byte 7: Timer high byte OR units flag ('A'=0x41, 'F'=0x46)
//   - Byte 8: Mute flag (bit 7)
//   - Remaining bytes: Reserved, sequence
//
// Verified via iOS PacketLogger capture on 2026-01-30
func ParseStatus(data []byte) (*Status, error) {
	if len(data) < 14 {
		return nil, fmt.Errorf("status packet too short: %d bytes (expected 14)", len(data))
	}

	if data[0] != StatusPrefix1 || data[1] != StatusPrefix2 {
		return nil, fmt.Errorf("invalid status prefix: %02x %02x (expected 59 0b)", data[0], data[1])
	}

	// Byte 3: Contains BOTH temperature AND LED status (verified via PacketLogger)
	// Bit 7 (0x80): LED flag (0 = LEDs ON, 1 = LEDs OFF)
	// Bits 0-6: Actual temperature raw value
	ledOff := (data[3] & 0x80) != 0
	tempRaw := data[3] & 0x7F // Mask off LED bit to get temp

	// Actual air temp formula: temp_f = tempRaw * 0.9 + 32
	// This is the V3-aligned formula (byte/2 = °C, then convert to °F)
	actualTempF := float64(tempRaw)*0.9 + 32.0

	status := &Status{
		RawBytes:    make([]byte, len(data)),
		ActualTempF: actualTempF,
		FanRaw:      data[4],
		Mode:        Mode(data[5]),
		LEDOff:      ledOff,
	}
	copy(status.RawBytes, data)
	if len(data) > 7 {
		status.ZoneHigh = (data[7] & 0x80) != 0
	}

	// Determine mode using both mode byte and fan byte
	status.IsCool = IsCoolMode(data[5], data[4])
	isHeat := IsHeatMode(data[5], data[4])
	isTurbo := IsTurboMode(data[5], data[4])

	// Parse based on mode
	if status.IsCool {
		// COOL mode: byte 4 encodes fan percentage
		// fan% = (byte4 - 96) * 5
		// Range: byte4 97-116 → 5-100%
		status.FanPercent = (int(data[4]) - 96) * 5
		if status.FanPercent < 0 {
			status.FanPercent = 0
		}
		if status.FanPercent > 100 {
			status.FanPercent = 100
		}
		// Long timer: high nibble of byte5 = hours, low 12 bits = minutes * 64
		timerSecs := decodeLongTimerSeconds(data[5], data[6])
		status.TimeRemain = time.Duration(timerSecs) * time.Second
		status.TargetTempF = 0 // Not applicable in COOL mode
	} else if isHeat {
		// HEAT mode (verified via raw packet capture 2026-01-31):
		// - Byte 4: fan encoding, fan_percent = (byte4 - 64) * 5
		// - Byte 7: target temp (lower 7 bits), temp_f = (byte7 & 0x7F) * 0.9 + 32
		status.FanRaw = data[4]
		status.FanPercent = (int(data[4]) - 64) * 5
		if status.FanPercent < 0 {
			status.FanPercent = 0
		}
		if status.FanPercent > 100 {
			status.FanPercent = 100
		}

		// Target temp is in byte 7, not byte 4!
		if len(data) > 7 {
			status.TargetTempF = float64(data[7]&0x7F)*0.9 + 32.0
		}

		// Timer: high nibble of byte5 = hours, low 12 bits = minutes * 64
		timerSecs := decodeLongTimerSeconds(data[5], data[6])
		status.TimeRemain = time.Duration(timerSecs) * time.Second
	} else if isTurbo {
		// TURBO mode: byte 4 encodes fan percentage (0x21-0x34 => 5-100%).
		status.FanRaw = data[4]
		if fanPct, ok := TurboFanPercent(data[4]); ok {
			status.FanPercent = fanPct
		} else {
			status.FanPercent = 100
		}
		status.TargetTempF = 109.0
		// Timer: use the same long-timer Q6 minutes encoding as COOL/HEAT
		timerSecs := decodeLongTimerSeconds(data[5], data[6])
		status.TimeRemain = time.Duration(timerSecs) * time.Second
	} else if data[5] == 0x00 {
		// OFF mode (mode byte 0x00 with no recognizable fan encoding)
		status.TargetTempF = 0
		status.FanPercent = 0
		status.FanRaw = data[4]
		status.TimeRemain = 0
	} else {
		// TRANSITIONING or unknown mode
		status.TargetTempF = 0
		status.FanPercent = 0
		status.FanRaw = data[4]
		status.TimeRemain = 0
	}

	// Byte 8: Mute flag (verified via PacketLogger)
	// Bit 7 (0x80): Mute status (0 = sounds ON, 1 = muted)
	if len(data) > 8 {
		status.Muted = (data[8] & 0x80) != 0
	}
	if len(data) > 11 {
		used := int(data[11])
		remain := 600 - used
		if remain < 0 {
			remain = 0
		}
		status.TurboAllowanceUsedSec = used
		status.TurboAllowanceRemain = time.Duration(remain) * time.Second
		status.TurboAllowanceValid = true
	}

	return status, nil
}

// String returns a human-readable status string
func (s *Status) String() string {
	muteStr := "Sounds: On"
	if s.Muted {
		muteStr = "Sounds: Muted"
	}
	ledStr := "LEDs: On"
	if s.LEDOff {
		ledStr = "LEDs: Off"
	}

	if s.IsCool {
		return fmt.Sprintf("Mode: COOL, Actual Temp: %.1f°F, Fan: %d%%, Time Remaining: %v, %s, %s",
			s.ActualTempF, s.FanPercent, s.TimeRemain, muteStr, ledStr)
	}
	return fmt.Sprintf("Mode: %s, Actual Temp: %.1f°F, Fan Level: %d, Time Remaining: %v, %s, %s",
		s.Mode, s.ActualTempF, s.FanPercent, s.TimeRemain, muteStr, ledStr)
}

// Global adapter singleton
var (
	adapter     *bluetooth.Adapter
	adapterOnce sync.Once
	adapterErr  error
)

// getAdapter returns the global BLE adapter (singleton)
func getAdapter() (*bluetooth.Adapter, error) {
	adapterOnce.Do(func() {
		adapter = bluetooth.DefaultAdapter
		adapterErr = adapter.Enable()
	})
	return adapter, adapterErr
}

// Device represents a BedJet V2 device
type Device struct {
	device     bluetooth.Device
	address    bluetooth.Address
	addressStr string
	name       string
	connected  bool
	rxChar     bluetooth.DeviceCharacteristic
	txChar     bluetooth.DeviceCharacteristic
	hasRx      bool
	hasTx      bool
	verbose    bool
	mu         sync.Mutex
	lastStatus *Status
	statusChan chan *Status
}

// ScanResult represents a discovered BedJet device
type ScanResult struct {
	Address string
	Name    string
	RSSI    int
}

// NewDevice creates a new Device instance
func NewDevice(verbose bool) *Device {
	return &Device{
		verbose:    verbose,
		statusChan: make(chan *Status, 10),
	}
}

// log prints debug information if verbose mode is enabled
func (d *Device) log(format string, args ...interface{}) {
	if d.verbose {
		fmt.Printf("[DEBUG] "+format+"\n", args...)
	}
}

// Scan searches for BedJet devices
func (d *Device) Scan(timeout time.Duration) ([]ScanResult, error) {
	adapter, err := getAdapter()
	if err != nil {
		return nil, fmt.Errorf("failed to enable adapter: %w", err)
	}

	d.log("Adapter initialized, starting scan...")

	var results []ScanResult
	var mu sync.Mutex
	foundOne := make(chan struct{}, 1)
	scanErr := make(chan error, 1)

	// Start scanning in a goroutine (Scan blocks until StopScan)
	go func() {
		err := adapter.Scan(func(adapter *bluetooth.Adapter, device bluetooth.ScanResult) {
			name := device.LocalName()
			isBedJet := false

			// BedJet devices typically have "BEDJET" in their name
			if strings.Contains(strings.ToUpper(name), "BEDJET") {
				isBedJet = true
			}

			// Also check for the service UUID in advertised services
			if device.HasServiceUUID(ServiceUUID) {
				isBedJet = true
			}

			if isBedJet {
				addrStr := device.Address.String()
				d.log("Found BedJet: %s (%s) RSSI: %d", name, addrStr, device.RSSI)
				mu.Lock()
				// Check for duplicates
				found := false
				for _, r := range results {
					if r.Address == addrStr {
						found = true
						break
					}
				}
				if !found {
					results = append(results, ScanResult{
						Address: addrStr,
						Name:    name,
						RSSI:    int(device.RSSI),
					})
					// Signal that we found one (for early exit)
					select {
					case foundOne <- struct{}{}:
					default:
					}
				}
				mu.Unlock()
			}
		})
		scanErr <- err
	}()

	// Wait for either: timeout, first device found + 1s, or scan error
	select {
	case <-foundOne:
		// Found a device, wait a bit more for others then stop
		time.Sleep(1 * time.Second)
	case <-time.After(timeout):
		// Timeout reached
	case err := <-scanErr:
		if err != nil {
			return nil, fmt.Errorf("scan failed: %w", err)
		}
	}

	adapter.StopScan()

	// Wait briefly for scan goroutine to finish
	select {
	case <-scanErr:
	case <-time.After(500 * time.Millisecond):
	}

	return results, nil
}

// Connect establishes a connection to the BedJet device
func (d *Device) Connect(addressStr string) error {
	d.mu.Lock()
	defer d.mu.Unlock()

	adapter, err := getAdapter()
	if err != nil {
		return fmt.Errorf("failed to enable adapter: %w", err)
	}

	d.log("Connecting to %s...", addressStr)

	// Always scan to find the device - this works on both macOS (UUID format) and Linux (MAC format)
	var foundDevice *bluetooth.ScanResult
	var foundMu sync.Mutex
	scanDone := make(chan struct{}, 1)
	scanErr := make(chan error, 1)

	// Start scanning in a goroutine (Scan blocks until StopScan)
	go func() {
		err := adapter.Scan(func(adapter *bluetooth.Adapter, device bluetooth.ScanResult) {
			if strings.EqualFold(device.Address.String(), addressStr) {
				d.log("Found target device!")
				foundMu.Lock()
				if foundDevice == nil {
					result := device // Copy
					foundDevice = &result
					select {
					case scanDone <- struct{}{}:
					default:
					}
				}
				foundMu.Unlock()
			}
		})
		scanErr <- err
	}()

	// Wait for device, timeout, or scan error
	select {
	case <-scanDone:
		adapter.StopScan()
	case <-time.After(10 * time.Second):
		adapter.StopScan()
		return fmt.Errorf("device not found within timeout: %s", addressStr)
	case err := <-scanErr:
		if err != nil {
			return fmt.Errorf("scan for device failed: %w", err)
		}
	}

	// Wait briefly for scan goroutine to finish
	select {
	case <-scanErr:
	case <-time.After(500 * time.Millisecond):
	}

	if foundDevice == nil {
		return fmt.Errorf("device not found: %s", addressStr)
	}

	d.addressStr = addressStr
	d.name = foundDevice.LocalName()

	// Connect to the device with timeout
	connectDone := make(chan error, 1)
	go func() {
		device, err := adapter.Connect(foundDevice.Address, bluetooth.ConnectionParams{})
		if err != nil {
			connectDone <- err
			return
		}
		d.device = device
		d.address = foundDevice.Address
		d.connected = true
		connectDone <- nil
	}()

	select {
	case err := <-connectDone:
		if err != nil {
			return fmt.Errorf("failed to connect: %w", err)
		}
	case <-time.After(15 * time.Second):
		return fmt.Errorf("connection timeout (15s): device not responding")
	}

	d.log("Connected! Discovering services...")

	// Discover services
	services, err := d.device.DiscoverServices([]bluetooth.UUID{ServiceUUID})
	if err != nil {
		return fmt.Errorf("failed to discover services: %w", err)
	}

	d.log("Found %d services", len(services))

	for _, service := range services {
		d.log("Service: %s", service.UUID().String())

		// Discover characteristics
		chars, err := service.DiscoverCharacteristics([]bluetooth.UUID{RxUUID, TxUUID})
		if err != nil {
			d.log("Failed to discover characteristics: %v", err)
			continue
		}

		for _, char := range chars {
			d.log("  Characteristic: %s", char.UUID().String())

			// Check if this is the RX characteristic (for writing commands)
			if char.UUID() == RxUUID {
				d.log("    -> RX (write) characteristic found!")
				d.rxChar = char
				d.hasRx = true
			}

			// Check if this is the TX characteristic (for notifications)
			if char.UUID() == TxUUID {
				d.log("    -> TX (notify) characteristic found!")
				d.txChar = char
				d.hasTx = true
			}
		}
	}

	if !d.hasRx {
		return fmt.Errorf("RX characteristic not found")
	}

	// Set up notifications if TX characteristic is available
	if d.hasTx {
		d.log("Enabling notifications on TX characteristic...")
		err = d.txChar.EnableNotifications(func(buf []byte) {
			d.log("Received notification: % x", buf)
			if status, err := ParseStatus(buf); err == nil {
				d.mu.Lock()
				d.lastStatus = status
				d.mu.Unlock()
				select {
				case d.statusChan <- status:
				default:
					// Channel full, drop oldest
				}
			}
		})
		if err != nil {
			d.log("Warning: failed to enable notifications: %v", err)
		}
	}

	// Send init command
	d.log("Sending INIT command...")
	if err := d.writeCommandUnlocked(CmdInit); err != nil {
		return fmt.Errorf("failed to send init: %w", err)
	}

	return nil
}

// Disconnect closes the connection to the BedJet
func (d *Device) Disconnect() error {
	d.mu.Lock()
	defer d.mu.Unlock()

	if !d.connected {
		return nil
	}

	err := d.device.Disconnect()
	d.connected = false
	return err
}

// writeCommandUnlocked sends a command to the BedJet (caller must hold lock)
func (d *Device) writeCommandUnlocked(cmd []byte) error {
	if !d.hasRx {
		return fmt.Errorf("not connected or RX characteristic not found")
	}

	d.log("Writing command: % x", cmd)

	// Use Write (with response) like the iOS app does
	_, err := d.rxChar.Write(cmd)
	if err != nil {
		d.log("Write with response failed, trying without response: %v", err)
		// Fall back to WriteWithoutResponse
		_, err = d.rxChar.WriteWithoutResponse(cmd)
		if err != nil {
			return fmt.Errorf("write failed: %w", err)
		}
	}

	return nil
}

// writeCommand sends a command to the BedJet
func (d *Device) writeCommand(cmd []byte) error {
	d.mu.Lock()
	defer d.mu.Unlock()
	return d.writeCommandUnlocked(cmd)
}

// SetMode sets the BedJet operating mode
func (d *Device) SetMode(mode Mode) error {
	var cmd []byte
	switch mode {
	case ModeOff:
		return fmt.Errorf("use TurnOff() to power down (mode toggles are required)")
	case ModeCool:
		cmd = CmdModeCool
	case ModeHeat:
		cmd = CmdModeHeat
	case ModeTurbo:
		cmd = CmdModeTurbo
	default:
		return fmt.Errorf("unknown mode: %v", mode)
	}

	return d.writeCommand(cmd)
}

// SetTemperature sets the target temperature in Fahrenheit
func (d *Device) SetTemperature(tempF int) error {
	if tempF < 72 || tempF > 104 {
		return fmt.Errorf("temperature must be between 72 and 104°F")
	}

	cmd := MakeTempCommand(tempF)
	return d.writeCommand(cmd)
}

// SetFanUp increases the fan speed by 5%
func (d *Device) SetFanUp() error {
	return d.writeCommand(CmdFanUp)
}

// SetFanDown decreases the fan speed by 5%
func (d *Device) SetFanDown() error {
	return d.writeCommand(CmdFanDown)
}

// SetSettings configures beep and LED settings
func (d *Device) SetSettings(settings SettingsFlags) error {
	cmd := MakeSettingsCommand(settings)
	return d.writeCommand(cmd)
}

// SetMute controls the beep sounds
// mute=true silences beeps, mute=false enables beeps
// Note: This affects only beeps, LEDs remain unchanged
// Since we can't read current LED state, this sends the mute-only command
func (d *Device) SetMute(mute bool) error {
	var settings SettingsFlags
	if mute {
		settings = SettingsSilence // Beeps OFF, LEDs ON
	} else {
		settings = SettingsDefault // Beeps ON, LEDs ON
	}
	return d.SetSettings(settings)
}

// SetLED controls the LED indicator lights
// on=true enables LEDs, on=false disables LEDs
// Note: This affects only LEDs, beeps remain unchanged
// Since we can't read current mute state, this sends the LED-only command
func (d *Device) SetLED(on bool) error {
	var settings SettingsFlags
	if on {
		settings = SettingsDefault // Beeps ON, LEDs ON
	} else {
		settings = SettingsNoLEDs // Beeps ON, LEDs OFF
	}
	return d.SetSettings(settings)
}

// SetFan sets the fan speed directly (5-100%)
// This is mode-aware: uses different commands for HEAT, COOL, and TURBO modes
// Preserves the current timer from status.
// IMPORTANT: Direct fan commands will switch modes if the wrong mode command is sent.
// Use fan-up/fan-down (58 02 01 04/05) for mode-agnostic fan adjustment.
func (d *Device) SetFan(percent int) error {
	if percent < 5 || percent > 100 {
		return fmt.Errorf("fan speed must be between 5 and 100%%")
	}
	if percent%5 != 0 {
		return fmt.Errorf("fan speed must be a multiple of 5%%")
	}

	// Get current status to determine mode and timer
	d.mu.Lock()
	status := d.lastStatus
	d.mu.Unlock()

	// Extract hours and minutes from current timer
	hours := 0
	minutes := 0
	tempF := 72 // Default temp
	if status != nil && status.TimeRemain > 0 {
		totalMins := int(status.TimeRemain.Minutes())
		hours = totalMins / 60
		minutes = totalMins % 60
	}

	var cmd []byte
	if status != nil {
		if status.IsCool {
			cmd = MakeFanCommandCoolFull(percent, tempF, hours, minutes)
		} else if IsTurboMode(byte(status.Mode), status.FanRaw) {
			cmd = MakeFanCommandTurboFull(percent, tempF, hours, minutes)
		} else {
			// HEAT mode - extract target temp
			if status.TargetTempF > 0 {
				tempF = int(status.TargetTempF)
				if tempF < 72 {
					tempF = 72
				}
				if tempF > 104 {
					tempF = 104
				}
			}
			cmd = MakeFanCommandHeatFull(percent, tempF, hours, minutes)
		}
	} else {
		// No status available - use HEAT as default with 10h timer
		cmd = MakeFanCommandHeatFull(percent, tempF, 10, 0)
	}

	return d.writeCommand(cmd)
}

// SetFanForMode sets the fan speed for a specific mode
// Preserves the current timer from status.
func (d *Device) SetFanForMode(percent int, isCool bool) error {
	if percent < 5 || percent > 100 {
		return fmt.Errorf("fan speed must be between 5 and 100%%")
	}
	if percent%5 != 0 {
		return fmt.Errorf("fan speed must be a multiple of 5%%")
	}

	// Get current status to preserve timer
	d.mu.Lock()
	status := d.lastStatus
	d.mu.Unlock()

	hours := 10 // Default 10h
	minutes := 0
	tempF := 72
	if status != nil && status.TimeRemain > 0 {
		totalMins := int(status.TimeRemain.Minutes())
		hours = totalMins / 60
		minutes = totalMins % 60
	}
	if status != nil && status.TargetTempF > 0 {
		tempF = int(status.TargetTempF)
		if tempF < 72 {
			tempF = 72
		}
		if tempF > 104 {
			tempF = 104
		}
	}

	var cmd []byte
	if isCool {
		cmd = MakeFanCommandCoolFull(percent, tempF, hours, minutes)
	} else {
		cmd = MakeFanCommandHeatFull(percent, tempF, hours, minutes)
	}

	return d.writeCommand(cmd)
}

// SetFanForModeExplicit sets the fan speed with explicit mode selection
// mode: 0x01=TURBO, 0x02=HEAT, 0x03=COOL
// Preserves the current timer from status.
func (d *Device) SetFanForModeExplicit(percent int, mode byte) error {
	if percent < 5 || percent > 100 {
		return fmt.Errorf("fan speed must be between 5 and 100%%")
	}
	if percent%5 != 0 {
		return fmt.Errorf("fan speed must be a multiple of 5%%")
	}

	// Get current status to preserve timer
	d.mu.Lock()
	status := d.lastStatus
	d.mu.Unlock()

	hours := 10 // Default 10h
	minutes := 0
	tempF := 72
	if status != nil && status.TimeRemain > 0 {
		totalMins := int(status.TimeRemain.Minutes())
		hours = totalMins / 60
		minutes = totalMins % 60
	}
	if status != nil && status.TargetTempF > 0 {
		tempF = int(status.TargetTempF)
		if tempF < 72 {
			tempF = 72
		}
		if tempF > 104 {
			tempF = 104
		}
	}

	var cmd []byte
	switch mode {
	case 0x01: // TURBO
		cmd = MakeFanCommandTurboFull(percent, tempF, hours, minutes)
	case 0x02: // HEAT
		cmd = MakeFanCommandHeatFull(percent, tempF, hours, minutes)
	case 0x03: // COOL
		cmd = MakeFanCommandCoolFull(percent, tempF, hours, minutes)
	default:
		return fmt.Errorf("unknown mode: 0x%02x (use 0x01=TURBO, 0x02=HEAT, 0x03=COOL)", mode)
	}

	return d.writeCommand(cmd)
}

// SetTimer sets the auto-shutoff timer for the current mode.
// Uses the extended command format and preserves current mode, fan, and temp.
func (d *Device) SetTimer(hours int, minutes int, timeout time.Duration) error {
	if hours < 0 || minutes < 0 || minutes > 59 {
		return fmt.Errorf("invalid timer: hours=%d minutes=%d", hours, minutes)
	}
	totalMinutes := hours*60 + minutes
	if totalMinutes > 12*60 {
		return fmt.Errorf("timer exceeds 12h max: %dh%dm", hours, minutes)
	}

	status, err := d.GetStatus(timeout)
	if err != nil {
		return fmt.Errorf("failed to get status for timer: %w", err)
	}

	isCool := status.IsCool
	isHeat := IsHeatMode(byte(status.Mode), status.FanRaw)
	isTurbo := IsTurboMode(byte(status.Mode), status.FanRaw)

	var modeByte byte
	fanPercent := status.FanPercent
	tempF := 72

	switch {
	case isCool:
		modeByte = 0x03
		if fanPercent <= 0 {
			fanPercent = 50
		}
	case isTurbo:
		modeByte = 0x01
		fanPercent = 100
		tempF = 109
		if totalMinutes != 0 && totalMinutes != 5 && totalMinutes != 10 {
			return fmt.Errorf("turbo timer must be 5 or 10 minutes (got %dh%dm)", hours, minutes)
		}
	case isHeat:
		modeByte = 0x02
		if status.TargetTempF > 0 {
			tempF = int(status.TargetTempF + 0.5)
			if tempF > 104 {
				tempF = 104
			}
			if tempF < 72 {
				tempF = 72
			}
		}
		if fanPercent <= 0 {
			fanPercent = 50
		}
		if totalMinutes > 0 {
			if maxMinutes, ok := maxHeatRunMinutes(tempF, fanPercent); ok && totalMinutes > maxMinutes {
				return fmt.Errorf("timer exceeds HEAT auto-shutoff max (%dh%dm) for %d°F at %d%% fan",
					maxMinutes/60, maxMinutes%60, tempF, fanPercent)
			}
		}
	default:
		return fmt.Errorf("unknown mode for timer (mode=0x%02x)", status.Mode)
	}

	cmd := MakeTimerCommand(modeByte, fanPercent, tempF, hours, minutes)
	return d.writeCommand(cmd)
}

// TurnOff turns off the BedJet by toggling the current active mode
// Since mode commands are toggles, we need to know the current mode first
func (d *Device) TurnOff(timeout time.Duration) error {
	// Get current status to determine which mode to toggle
	status, err := d.GetStatus(timeout)
	if err != nil {
		// If we can't get status, try toggling common modes
		d.log("Could not get status, trying to toggle HEAT mode")
		return d.writeCommand(CmdModeHeat)
	}

	// If already off, nothing to do
	if status.Mode == ModeOff && !status.IsCool {
		d.log("Device already off")
		return nil
	}

	// Toggle the current mode to turn it off
	var cmd []byte
	if status.IsCool {
		d.log("Device in COOL mode, toggling COOL to turn off")
		cmd = CmdModeCool
	} else {
		switch {
		case IsTurboMode(byte(status.Mode), status.FanRaw):
			d.log("Device in TURBO mode, toggling TURBO to turn off")
			cmd = CmdModeTurbo
		case IsHeatMode(byte(status.Mode), status.FanRaw):
			d.log("Device in HEAT mode, toggling HEAT to turn off")
			cmd = CmdModeHeat
		case status.Mode == ModeTrans1 || status.Mode == ModeTrans2 || status.Mode == ModeTrans3:
			// Transitional - try HEAT since that's most common
			d.log("Device transitioning (0x%02x), toggling HEAT to turn off", status.Mode)
			cmd = CmdModeHeat
		default:
			// Unknown mode, try HEAT toggle
			d.log("Device in unknown mode 0x%02x, toggling HEAT", status.Mode)
			cmd = CmdModeHeat
		}
	}

	return d.writeCommand(cmd)
}

// GetStatus returns the last received status or waits for a new one
func (d *Device) GetStatus(timeout time.Duration) (*Status, error) {
	// First check if we have a cached status
	d.mu.Lock()
	if d.lastStatus != nil {
		status := d.lastStatus
		d.mu.Unlock()
		return status, nil
	}
	d.mu.Unlock()

	// Wait for a status notification
	select {
	case status := <-d.statusChan:
		return status, nil
	case <-time.After(timeout):
		return nil, fmt.Errorf("timeout waiting for status")
	}
}

// WaitForStatus waits for the next status notification (ignores cached status).
func (d *Device) WaitForStatus(timeout time.Duration) (*Status, error) {
	select {
	case status := <-d.statusChan:
		return status, nil
	case <-time.After(timeout):
		return nil, fmt.Errorf("timeout waiting for status")
	}
}

// IsConnected returns true if the device is connected
func (d *Device) IsConnected() bool {
	d.mu.Lock()
	defer d.mu.Unlock()
	return d.connected
}

// SendRawCommand sends a raw command byte slice
func (d *Device) SendRawCommand(cmd []byte) error {
	return d.writeCommand(cmd)
}
