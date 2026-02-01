// BedJet CLI - A command-line tool for controlling BedJet V2 devices via Bluetooth LE
package main

import (
	"fmt"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"github.com/spf13/cobra"
)

var (
	verbose     bool
	address     string
	scanTimeout int
	noCache     bool
	statusWatch bool
)

const cacheFileName = ".bedjet_id"
const cliVersion = "0.1.0"

func main() {
	rootCmd := &cobra.Command{
		Use:   "bedjet-cli",
		Short: "BedJet V2 Bluetooth LE control tool",
		Long: `A command-line tool for controlling BedJet V2 devices via Bluetooth LE.

This tool uses the ISSC Transparent UART service to communicate with BedJet devices.
It supports both Linux (BlueZ) and macOS (CoreBluetooth) via tinygo-org/bluetooth.

Auto-discovery: If no address is provided (-a), the tool will:
  1. Check for a cached address in ~/.bedjet_id
  2. If cached address fails, scan for BedJet devices
  3. Use the first BedJet found and cache its address`,
		Version: cliVersion,
	}
	rootCmd.SetVersionTemplate("bedjet-cli {{.Version}}\n")
	rootCmd.SetHelpTemplate(`bedjet-cli {{.Version}}
{{.Short}}

Usage:
  {{.UseLine}}

Auto-discovery: If no address is provided (-a), the tool will:
  1. Check for a cached address in ~/.bedjet_id
  2. If cached address fails, scan for BedJet devices
  3. Use the first BedJet found and cache its address

{{if .HasAvailableSubCommands}}Commands:
{{range .Commands}}{{if (and (not .Hidden) .IsAvailableCommand)}}  {{rpad .Name .NamePadding }} {{.Short}}
{{end}}{{end}}{{end}}
{{if .HasAvailableLocalFlags}}Flags:
{{.LocalFlags.FlagUsages | trimTrailingWhitespaces}}
{{end}}{{if .HasAvailableInheritedFlags}}Global Flags:
{{.InheritedFlags.FlagUsages | trimTrailingWhitespaces}}
{{end}}
`)

	rootCmd.PersistentFlags().BoolVarP(&verbose, "verbose", "v", false, "Enable verbose debug output")
	rootCmd.PersistentFlags().StringVarP(&address, "address", "a", "", "BedJet MAC address (auto-discovers if not provided)")
	rootCmd.PersistentFlags().BoolVar(&noCache, "no-cache", false, "Skip cache and force fresh scan")

	// Disable auto-generated completion command
	rootCmd.CompletionOptions.DisableDefaultCmd = true

	// Scan command
	scanCmd := &cobra.Command{
		Use:   "scan",
		Short: "Scan for BedJet devices",
		Long:  "Scan for nearby BedJet V2 devices and display their addresses",
		RunE:  runScan,
	}
	scanCmd.Flags().IntVarP(&scanTimeout, "timeout", "t", 10, "Scan timeout in seconds")
	rootCmd.AddCommand(scanCmd)

	// Connect command (just test connection)
	connectCmd := &cobra.Command{
		Use:   "connect",
		Short: "Test connection to a BedJet",
		Long:  "Connect to a BedJet device and display discovered services/characteristics",
		RunE:  runConnect,
	}
	rootCmd.AddCommand(connectCmd)

	// Status command
	statusCmd := &cobra.Command{
		Use:   "status",
		Short: "Get BedJet status",
		Long:  "Connect to the BedJet and retrieve current status information",
		RunE:  runStatus,
	}
	statusCmd.Flags().BoolVarP(&statusWatch, "watch", "w", false, "Keep connection open and print status updates")
	rootCmd.AddCommand(statusCmd)

	// Heat command
	heatCmd := &cobra.Command{
		Use:   "heat",
		Short: "Toggle BedJet HEAT mode",
		Long:  "Toggle HEAT mode on/off. Note: BedJet V2 mode commands are toggles.",
		RunE:  runHeat,
	}
	rootCmd.AddCommand(heatCmd)

	// Cool command
	coolCmd := &cobra.Command{
		Use:   "cool",
		Short: "Toggle BedJet COOL mode",
		Long:  "Toggle COOL mode on/off. Note: BedJet V2 mode commands are toggles.",
		RunE:  runCool,
	}
	rootCmd.AddCommand(coolCmd)

	// Off command
	offCmd := &cobra.Command{
		Use:   "off",
		Short: "Turn BedJet off",
		RunE:  runOff,
	}
	rootCmd.AddCommand(offCmd)

	// Turbo command
	turboCmd := &cobra.Command{
		Use:   "turbo",
		Short: "Toggle BedJet TURBO mode",
		Long:  "Toggle TURBO mode on/off. Note: BedJet V2 mode commands are toggles.",
		RunE:  runTurbo,
	}
	rootCmd.AddCommand(turboCmd)

	// Set-temp command
	setTempCmd := &cobra.Command{
		Use:   "set-temp [temperature]",
		Short: "Set target temperature (72-104°F)",
		Long:  "Set the target temperature in Fahrenheit. Valid range is 72-104°F.",
		Args:  cobra.ExactArgs(1),
		RunE:  runSetTemp,
	}
	rootCmd.AddCommand(setTempCmd)

	// Fan-up command
	fanUpCmd := &cobra.Command{
		Use:   "fan-up",
		Short: "Increase fan speed",
		Long:  "Increase fan speed. Works in all modes (HEAT, COOL, TURBO).",
		RunE:  runFanUp,
	}
	rootCmd.AddCommand(fanUpCmd)

	// Fan-down command
	fanDownCmd := &cobra.Command{
		Use:   "fan-down",
		Short: "Decrease fan speed",
		Long:  "Decrease fan speed. Works in all modes (HEAT, COOL, TURBO).",
		RunE:  runFanDown,
	}
	rootCmd.AddCommand(fanDownCmd)

	// Set-fan command
	setFanCmd := &cobra.Command{
		Use:   "set-fan [percentage]",
		Short: "Set fan speed directly (5-100%, 5% steps)",
		Long: `Set fan speed directly to a specific percentage.

This command is MODE-AWARE and uses the appropriate command for the current mode:
- HEAT mode:  58 07 0E 02 [step] [byte5] 00 13 ... (5-100% in 5% steps)
- COOL mode:  58 07 0E 03 [step] [byte5] 09 3B ... (5-100% in 5% steps)
- TURBO mode: 58 07 0E 01 [step] [byte5] 00 04 ... (5-100% in 5% steps)

Fan encoding: step = percent / 5 (step × 5 = percent). Valid values: 5-100 in 5% steps.
BYTE5 = current_temp × 0.75 + 0x80 (verified via PacketLogger)

The command will detect the current mode automatically.`,
		Args: cobra.ExactArgs(1),
		RunE: runSetFan,
	}
	setFanCmd.Aliases = []string{"fan-set"}
	rootCmd.AddCommand(setFanCmd)

	// Set-timer command
	setTimerCmd := &cobra.Command{
		Use:   "set-timer [minutes|H:M|H M]",
		Short: "Set auto-shutoff timer",
		Long: `Set the auto-shutoff timer using the extended command format.

Examples:
  bedjet-cli set-timer 90     (90 minutes)
  bedjet-cli set-timer 1:30   (1 hour 30 minutes)
  bedjet-cli set-timer 1 30   (1 hour 30 minutes)

Notes:
  - Uses current mode, fan, and temperature from status.
  - HEAT mode enforces app max runtime limits per temp+fan.
  - TURBO only supports 5 or 10 minutes.`,
		Args: cobra.RangeArgs(1, 2),
		RunE: runSetTimer,
	}
	rootCmd.AddCommand(setTimerCmd)

	// Mute command with on/off subcommands
	muteCmd := &cobra.Command{
		Use:   "mute",
		Short: "Control beep sounds",
		Long:  "Control BedJet beep sounds (mute on = silent, mute off = beeps enabled)",
	}
	muteOnCmd := &cobra.Command{
		Use:   "on",
		Short: "Mute beeps (silence)",
		RunE:  runMuteOn,
	}
	muteOffCmd := &cobra.Command{
		Use:   "off",
		Short: "Unmute beeps (enable sounds)",
		RunE:  runMuteOff,
	}
	muteCmd.AddCommand(muteOnCmd)
	muteCmd.AddCommand(muteOffCmd)
	rootCmd.AddCommand(muteCmd)

	// LED command with on/off subcommands
	ledCmd := &cobra.Command{
		Use:   "led",
		Short: "Control LED lights",
		Long:  "Control BedJet LED indicator lights",
	}
	ledOnCmd := &cobra.Command{
		Use:   "on",
		Short: "Turn LEDs on",
		RunE:  runLedOn,
	}
	ledOffCmd := &cobra.Command{
		Use:   "off",
		Short: "Turn LEDs off",
		RunE:  runLedOff,
	}
	ledCmd.AddCommand(ledOnCmd)
	ledCmd.AddCommand(ledOffCmd)
	rootCmd.AddCommand(ledCmd)

	// Clear-cache command
	clearCacheCmd := &cobra.Command{
		Use:   "clear-cache",
		Short: "Clear the cached BedJet address",
		RunE:  runClearCache,
	}
	rootCmd.AddCommand(clearCacheCmd)

	if err := rootCmd.Execute(); err != nil {
		os.Exit(1)
	}
}

// getCachePath returns the path to the cache file
func getCachePath() string {
	home, err := os.UserHomeDir()
	if err != nil {
		return cacheFileName
	}
	return filepath.Join(home, cacheFileName)
}

// loadCachedAddress loads the cached BedJet address from file
func loadCachedAddress() string {
	data, err := os.ReadFile(getCachePath())
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(data))
}

// saveCachedAddress saves the BedJet address to cache file
func saveCachedAddress(addr string) error {
	return os.WriteFile(getCachePath(), []byte(addr+"\n"), 0644)
}

// clearCachedAddress removes the cache file
func clearCachedAddress() error {
	path := getCachePath()
	if _, err := os.Stat(path); os.IsNotExist(err) {
		return nil
	}
	return os.Remove(path)
}

// getAddress returns the BedJet address to use, with auto-discovery and caching
func getAddress() (string, error) {
	// If address provided via flag, use it directly
	if address != "" {
		return address, nil
	}

	// Try cached address first (unless --no-cache)
	if !noCache {
		cached := loadCachedAddress()
		if cached != "" {
			if verbose {
				fmt.Printf("[DEBUG] Using cached address: %s\n", cached)
			}
			return cached, nil
		}
	}

	// No cached address or cache disabled, scan for device
	fmt.Println("No BedJet address specified, scanning...")

	device := NewDevice(verbose)
	results, err := device.Scan(5 * time.Second)
	if err != nil {
		return "", fmt.Errorf("scan failed: %w", err)
	}

	if len(results) == 0 {
		return "", fmt.Errorf("no BedJet devices found. Make sure your BedJet is powered on")
	}

	// Use the first device found
	addr := results[0].Address
	fmt.Printf("Found BedJet: %s (%s)\n", results[0].Name, addr)

	// Cache the address for future use
	if err := saveCachedAddress(addr); err != nil {
		if verbose {
			fmt.Printf("[DEBUG] Failed to cache address: %v\n", err)
		}
	} else {
		fmt.Printf("Address cached to %s\n", getCachePath())
	}

	return addr, nil
}

// connectWithRetry connects to BedJet with auto-discovery fallback
func connectWithRetry(device *Device) error {
	// Get address (from flag, cache, or scan)
	addr, err := getAddress()
	if err != nil {
		return err
	}

	// Try to connect
	err = device.Connect(addr)
	if err != nil {
		// Connection failed - on macOS this might be a go-ble library issue
		fmt.Println("\nConnection failed. Troubleshooting tips:")
		fmt.Println("  1. Make sure BedJet is powered on and in range")
		fmt.Println("  2. Close the BedJet iOS app if it's open (only one connection allowed)")
		fmt.Println("  3. Try power cycling the BedJet")
		fmt.Println()
		return fmt.Errorf("connection failed: %w", err)
	}

	return nil
}

func runScan(cmd *cobra.Command, args []string) error {
	fmt.Println("Scanning for BedJet devices...")
	fmt.Printf("Timeout: %d seconds\n\n", scanTimeout)

	device := NewDevice(verbose)
	results, err := device.Scan(time.Duration(scanTimeout) * time.Second)
	if err != nil {
		return fmt.Errorf("scan failed: %w", err)
	}

	if len(results) == 0 {
		fmt.Println("No BedJet devices found.")
		fmt.Println("\nTips:")
		fmt.Println("  - Make sure your BedJet is powered on")
		fmt.Println("  - Check that Bluetooth is enabled on your computer")
		fmt.Println("  - Try moving closer to the BedJet")
		fmt.Println("  - On Linux, ensure bluetoothd is running")
		return nil
	}

	fmt.Printf("Found %d BedJet device(s):\n\n", len(results))
	for i, r := range results {
		fmt.Printf("  %d. %s\n", i+1, r.Name)
		fmt.Printf("     Address: %s\n", r.Address)
		fmt.Printf("     RSSI: %d dBm\n\n", r.RSSI)
	}

	// Cache the first one found
	if err := saveCachedAddress(results[0].Address); err == nil {
		fmt.Printf("First device cached to %s\n", getCachePath())
	}

	return nil
}

func runConnect(cmd *cobra.Command, args []string) error {
	device := NewDevice(verbose)
	if err := connectWithRetry(device); err != nil {
		return err
	}
	defer device.Disconnect()

	fmt.Println("Successfully connected!")
	fmt.Println("Services and characteristics discovered successfully.")

	return nil
}

func runStatus(cmd *cobra.Command, args []string) error {
	device := NewDevice(verbose)
	if err := connectWithRetry(device); err != nil {
		return err
	}
	defer device.Disconnect()

	if !statusWatch {
		fmt.Println("Waiting for status update...")
		status, err := device.GetStatus(10 * time.Second)
		if err != nil {
			return fmt.Errorf("failed to get status: %w", err)
		}
		printStatus(status, verbose)
		return nil
	}

	fmt.Println("Monitoring status (Ctrl+C to stop)...")
	sig := make(chan os.Signal, 1)
	signal.Notify(sig, os.Interrupt)

	for {
		select {
		case <-sig:
			fmt.Println("\nStopped.")
			return nil
		default:
			status, err := device.WaitForStatus(15 * time.Second)
			if err != nil {
				if verbose {
					fmt.Printf("[DEBUG] %v\n", err)
				}
				continue
			}
			printStatus(status, verbose)
		}
	}
}

func printStatus(status *Status, verbose bool) {
	fmt.Println("\nBedJet Status:")
	fmt.Println("==============")

	// Mode
	modeName := GetModeString(byte(status.Mode), status.FanRaw)
	fmt.Printf("  Mode:           %s\n", modeName)

	// Actual Temp
	fmt.Printf("  Actual Temp:    %.1f°F\n", status.ActualTempF)

	// Target Temp (HEAT/TURBO modes)
	if (IsHeatMode(byte(status.Mode), status.FanRaw) || IsTurboMode(byte(status.Mode), status.FanRaw)) && status.TargetTempF > 0 {
		fmt.Printf("  Target Temp:    %.1f°F\n", status.TargetTempF)
	} else {
		fmt.Printf("  Target Temp:    -\n")
	}

	if status.ZoneHigh {
		fmt.Printf("  Zone:           High\n")
	} else {
		fmt.Printf("  Zone:           Low\n")
	}

	// Fan Speed
	if status.IsCool || IsHeatMode(byte(status.Mode), status.FanRaw) {
		if status.FanPercent > 0 {
			fmt.Printf("  Fan Speed:      %d%%\n", status.FanPercent)
		} else {
			fmt.Printf("  Fan Speed:      -\n")
		}
	} else if IsTurboMode(byte(status.Mode), status.FanRaw) {
		if status.FanPercent > 0 {
			fmt.Printf("  Fan Speed:      %d%% (turbo)\n", status.FanPercent)
		} else {
			fmt.Printf("  Fan Speed:      100%% (turbo)\n")
		}
	} else {
		fmt.Printf("  Fan Speed:      -\n")
	}

	// Time Remaining
	if status.TimeRemain > 0 {
		fmt.Printf("  Time Remaining: %v\n", status.TimeRemain)
	} else {
		fmt.Printf("  Time Remaining: -\n")
	}

	if status.TurboAllowanceValid {
		fmt.Printf("  Turbo Allowance: %v\n", status.TurboAllowanceRemain)
	}

	// Sounds (mute status)
	if status.Muted {
		fmt.Printf("  Sounds:         Muted\n")
	} else {
		fmt.Printf("  Sounds:         On\n")
	}

	// LEDs
	if status.LEDOff {
		fmt.Printf("  LEDs:           Off\n")
	} else {
		fmt.Printf("  LEDs:           On\n")
	}

	if verbose {
		fmt.Printf("\nRaw bytes: % x\n", status.RawBytes)
		if len(status.RawBytes) >= 7 {
			b4 := status.RawBytes[4]
			b5 := status.RawBytes[5]
			b6 := status.RawBytes[6]
			hours := int(b5 >> 4)
			subRaw := (int(b5&0x0F) << 8) | int(b6)
			q6Secs := (subRaw*60 + 32) / 64
			totalQ6 := hours*3600 + q6Secs
			timer5 := int(b6) * 5
			fmt.Printf("  [DEBUG] mode=0x%02x fan=0x%02x cool=%v heat=%v turbo=%v\n",
				b5, b4,
				IsCoolMode(b5, b4),
				IsHeatMode(b5, b4),
				IsTurboMode(b5, b4),
			)
			fmt.Printf("  [DEBUG] timer_q6=%dh%dm%ds (hours=%d subRaw=%d) timer_5s=%dm%ds\n",
				totalQ6/3600, (totalQ6%3600)/60, totalQ6%60, hours, subRaw, timer5/60, timer5%60)
			if len(status.RawBytes) >= 13 {
				b9 := status.RawBytes[9]
				b10 := status.RawBytes[10]
				b11 := status.RawBytes[11]
				b12 := status.RawBytes[12]
				le10 := int(b10) | int(b11)<<8
				le11 := int(b11) | int(b12)<<8
				fmt.Printf("  [DEBUG] extra=b9..b12=%02x %02x %02x %02x le10_11=%d le11_12=%d\n",
					b9, b10, b11, b12, le10, le11)
				remain := 600 - int(b11)
				if remain < 0 {
					remain = 0
				}
				fmt.Printf("  [DEBUG] turbo_used=%ds turbo_remaining=%ds\n", b11, remain)
			}
		}
	}
}

func runHeat(cmd *cobra.Command, args []string) error {
	device := NewDevice(verbose)
	if err := connectWithRetry(device); err != nil {
		return err
	}
	defer device.Disconnect()

	fmt.Println("Toggling HEAT mode...")
	if err := device.SetMode(ModeHeat); err != nil {
		return fmt.Errorf("failed to set mode: %w", err)
	}

	fmt.Println("HEAT mode toggled!")
	return nil
}

func runCool(cmd *cobra.Command, args []string) error {
	device := NewDevice(verbose)
	if err := connectWithRetry(device); err != nil {
		return err
	}
	defer device.Disconnect()

	fmt.Println("Toggling COOL mode...")
	if err := device.SetMode(ModeCool); err != nil {
		return fmt.Errorf("failed to set mode: %w", err)
	}

	fmt.Println("COOL mode toggled!")
	return nil
}

func runOff(cmd *cobra.Command, args []string) error {
	device := NewDevice(verbose)
	if err := connectWithRetry(device); err != nil {
		return err
	}
	defer device.Disconnect()

	fmt.Println("Turning BedJet OFF...")
	// TurnOff gets status first and toggles the current active mode
	if err := device.TurnOff(5 * time.Second); err != nil {
		return fmt.Errorf("failed to turn off: %w", err)
	}

	fmt.Println("BedJet turned OFF!")
	return nil
}

func runTurbo(cmd *cobra.Command, args []string) error {
	device := NewDevice(verbose)
	if err := connectWithRetry(device); err != nil {
		return err
	}
	defer device.Disconnect()

	fmt.Println("Toggling TURBO mode...")
	if err := device.SetMode(ModeTurbo); err != nil {
		return fmt.Errorf("failed to set mode: %w", err)
	}

	fmt.Println("TURBO mode toggled!")
	return nil
}

func runSetTemp(cmd *cobra.Command, args []string) error {
	temp, err := strconv.Atoi(args[0])
	if err != nil {
		return fmt.Errorf("invalid temperature: %w", err)
	}

	if temp < 72 || temp > 104 {
		return fmt.Errorf("temperature must be between 72 and 104°F")
	}

	device := NewDevice(verbose)
	if err := connectWithRetry(device); err != nil {
		return err
	}
	defer device.Disconnect()

	fmt.Printf("Setting temperature to %d°F...\n", temp)
	if err := device.SetTemperature(temp); err != nil {
		return fmt.Errorf("failed to set temperature: %w", err)
	}

	fmt.Printf("Temperature set to %d°F!\n", temp)
	return nil
}

func parseTimerArgs(args []string) (int, int, error) {
	if len(args) == 1 {
		if strings.Contains(args[0], ":") {
			parts := strings.SplitN(args[0], ":", 2)
			if len(parts) != 2 {
				return 0, 0, fmt.Errorf("invalid timer format: %s", args[0])
			}
			hours, err := strconv.Atoi(parts[0])
			if err != nil {
				return 0, 0, fmt.Errorf("invalid hours: %w", err)
			}
			minutes, err := strconv.Atoi(parts[1])
			if err != nil {
				return 0, 0, fmt.Errorf("invalid minutes: %w", err)
			}
			return hours, minutes, nil
		}
		minutes, err := strconv.Atoi(args[0])
		if err != nil {
			return 0, 0, fmt.Errorf("invalid minutes: %w", err)
		}
		return minutes / 60, minutes % 60, nil
	}
	if len(args) == 2 {
		hours, err := strconv.Atoi(args[0])
		if err != nil {
			return 0, 0, fmt.Errorf("invalid hours: %w", err)
		}
		minutes, err := strconv.Atoi(args[1])
		if err != nil {
			return 0, 0, fmt.Errorf("invalid minutes: %w", err)
		}
		return hours, minutes, nil
	}
	return 0, 0, fmt.Errorf("invalid timer arguments")
}

func runSetTimer(cmd *cobra.Command, args []string) error {
	hours, minutes, err := parseTimerArgs(args)
	if err != nil {
		return err
	}

	device := NewDevice(verbose)
	if err := connectWithRetry(device); err != nil {
		return err
	}
	defer device.Disconnect()

	fmt.Printf("Setting timer to %dh%dm...\n", hours, minutes)
	if err := device.SetTimer(hours, minutes, 5*time.Second); err != nil {
		return fmt.Errorf("failed to set timer: %w", err)
	}

	fmt.Println("Timer command sent!")
	return nil
}

func runFanUp(cmd *cobra.Command, args []string) error {
	device := NewDevice(verbose)
	if err := connectWithRetry(device); err != nil {
		return err
	}
	defer device.Disconnect()

	fmt.Println("Increasing fan speed...")
	if err := device.SetFanUp(); err != nil {
		return fmt.Errorf("failed to increase fan: %w", err)
	}

	fmt.Println("Fan speed increased!")
	return nil
}

func runFanDown(cmd *cobra.Command, args []string) error {
	device := NewDevice(verbose)
	if err := connectWithRetry(device); err != nil {
		return err
	}
	defer device.Disconnect()

	fmt.Println("Decreasing fan speed...")
	if err := device.SetFanDown(); err != nil {
		return fmt.Errorf("failed to decrease fan: %w", err)
	}

	fmt.Println("Fan speed decreased!")
	return nil
}

func runSetFan(cmd *cobra.Command, args []string) error {
	percent, err := strconv.Atoi(args[0])
	if err != nil {
		return fmt.Errorf("invalid fan percentage: %w", err)
	}

	if percent < 5 || percent > 100 {
		return fmt.Errorf("fan speed must be between 5 and 100%%")
	}
	if percent%5 != 0 {
		return fmt.Errorf("fan speed must be a multiple of 5%%")
	}

	device := NewDevice(verbose)
	if err := connectWithRetry(device); err != nil {
		return err
	}
	defer device.Disconnect()

	// Get current status to determine mode
	status, _ := device.GetStatus(5 * time.Second)

	// Fan steps are fixed at 5% increments.

	var modeName string
	var modeCmd byte
	if status != nil {
		if status.IsCool {
			modeName = "COOL"
			modeCmd = 0x03
		} else if IsTurboMode(byte(status.Mode), status.FanRaw) {
			modeName = "TURBO"
			modeCmd = 0x01
		} else {
			modeName = "HEAT"
			modeCmd = 0x02
		}
	} else {
		modeName = "HEAT"
		modeCmd = 0x02
	}

	fmt.Printf("Setting fan speed to %d%% (%s mode)...\n", percent, modeName)

	if err := device.SetFanForModeExplicit(percent, modeCmd); err != nil {
		return fmt.Errorf("failed to set fan speed: %w", err)
	}

	fmt.Printf("Fan speed set to %d%%!\n", percent)
	return nil
}

func runMuteOn(cmd *cobra.Command, args []string) error {
	device := NewDevice(verbose)
	if err := connectWithRetry(device); err != nil {
		return err
	}
	defer device.Disconnect()

	fmt.Println("Muting beeps...")
	if err := device.SetMute(true); err != nil {
		return fmt.Errorf("failed to mute: %w", err)
	}

	fmt.Println("Beeps muted!")
	return nil
}

func runMuteOff(cmd *cobra.Command, args []string) error {
	device := NewDevice(verbose)
	if err := connectWithRetry(device); err != nil {
		return err
	}
	defer device.Disconnect()

	fmt.Println("Unmuting beeps...")
	if err := device.SetMute(false); err != nil {
		return fmt.Errorf("failed to unmute: %w", err)
	}

	fmt.Println("Beeps enabled!")
	return nil
}

func runLedOn(cmd *cobra.Command, args []string) error {
	device := NewDevice(verbose)
	if err := connectWithRetry(device); err != nil {
		return err
	}
	defer device.Disconnect()

	fmt.Println("Turning LEDs on...")
	if err := device.SetLED(true); err != nil {
		return fmt.Errorf("failed to turn LEDs on: %w", err)
	}

	fmt.Println("LEDs turned on!")
	return nil
}

func runLedOff(cmd *cobra.Command, args []string) error {
	device := NewDevice(verbose)
	if err := connectWithRetry(device); err != nil {
		return err
	}
	defer device.Disconnect()

	fmt.Println("Turning LEDs off...")
	if err := device.SetLED(false); err != nil {
		return fmt.Errorf("failed to turn LEDs off: %w", err)
	}

	fmt.Println("LEDs turned off!")
	return nil
}

func runClearCache(cmd *cobra.Command, args []string) error {
	if err := clearCachedAddress(); err != nil {
		return fmt.Errorf("failed to clear cache: %w", err)
	}
	fmt.Printf("Cache cleared: %s\n", getCachePath())
	return nil
}
