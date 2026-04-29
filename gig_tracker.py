import datetime
import csv
import os

# ANSI Color Codes for terminal "beauty"
class Colors:
    HEADER = '\033[38;5;129m'
    OKBLUE = '\033[38;5;39m'
    OKCYAN = '\033[38;5;51m'
    OKGREEN = '\033[38;5;82m'
    WARNING = '\033[38;5;226m'
    FAIL = '\033[38;5;196m'
    ENDC = '\033[0m'
    BOLD = '\033[1m'
    UNDERLINE = '\033[4m'
    WHITE = '\033[38;5;255m'
    GRAY = '\033[38;5;244m'
    BG_PURPLE = '\033[48;5;57m'
    BG_CYAN = '\033[48;5;39m'
    NEON_VIOLET = '\033[38;5;93m'
    NEON_BLUE = '\033[38;5;45m'
    NEON_GREEN = '\033[38;5;46m'
    NEON_GOLD = '\033[38;5;214m'
    DARK_GRAY = '\033[38;5;236m'
    MAGENTA = '\033[38;5;201m'

class GigTracker:
    def __init__(self, filename="work_log.csv"):
        # In a real app, this would load from a file or database
        self.logs = []
        self.standard_mileage_rate = 0.725  # 2026 IRS business mileage rate
        self.filename = filename
        self._load_from_csv()

    def _load_from_csv(self):
        if os.path.exists(self.filename):
            try:
                with open(self.filename, mode='r', newline='', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        # Convert numeric fields back to float, handling potential header name differences
                        try:
                            entry = {
                                "date": row.get("Date") or row.get("date"),
                                "app": row.get("App") or row.get("app"),
                                "miles": float(row.get("Miles Driven") or row.get("miles") or 0),
                                "earnings": float(row.get("Earnings") or row.get("earnings") or 0),
                                "gas": float(row.get("Gas Cost") or row.get("gas") or 0),
                                "deduction": float(row.get("Tax Deduction") or row.get("deduction") or 0),
                                "net": float(row.get("Net Profit") or row.get("net") or 0)
                            }
                            self.logs.append(entry)
                        except (ValueError, TypeError):
                            continue
            except Exception as e:
                print(f"{Colors.FAIL}Error loading logs: {e}{Colors.ENDC}")

    def save_to_csv(self):
        field_map = {
            "date": "Date",
            "app": "App",
            "miles": "Miles Driven",
            "earnings": "Earnings",
            "gas": "Gas Cost",
            "net": "Net Profit",
            "deduction": "Tax Deduction"
        }
        keys = ["Date", "App", "Miles Driven", "Earnings", "Gas Cost", "Net Profit", "Tax Deduction"]
        try:
            with open(self.filename, mode='w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=keys)
                writer.writeheader()
                for log in self.logs:
                    row = {field_map[k]: v for k, v in log.items()}
                    writer.writerow(row)
            print(f"{Colors.OKGREEN}Data saved to {self.filename}{Colors.ENDC}")
        except Exception as e:
            print(f"{Colors.FAIL}Error saving logs: {e}{Colors.ENDC}")

    def log_session(self):
        print(f"\n{Colors.BOLD}{Colors.OKCYAN}┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓{Colors.ENDC}")
        print(f"{Colors.BOLD}{Colors.OKCYAN}┃          🚗  NEW WORK SESSION  🚗          ┃{Colors.ENDC}")
        print(f"{Colors.BOLD}{Colors.OKCYAN}┗━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┛{Colors.ENDC}")
        date = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        
        # 1. Platform selection
        print(f"\n{Colors.NEON_GOLD}➜ {Colors.BOLD}Platform Selection{Colors.ENDC} {Colors.GRAY}(e.g., Flex, Spark, Uber, DoorDash){Colors.ENDC}")
        app_name = input(f"  {Colors.BOLD}{Colors.WHITE}Platform Name > {Colors.ENDC}").strip().title()

        # 2. Mileage Tracking
        try:
            print(f"\n{Colors.NEON_BLUE}➜ {Colors.BOLD}Mileage Tracking{Colors.ENDC}")
            start_miles = float(input(f"  {Colors.WHITE}Start Odometer:{Colors.ENDC} "))
            end_miles = float(input(f"  {Colors.WHITE}End Odometer:  {Colors.ENDC} "))
            miles_driven = end_miles - start_miles
            if miles_driven < 0:
                print(f"  {Colors.MAGENTA}⚠️  Warning: Reverse mileage detected ({miles_driven:.1f} mi){Colors.ENDC}")
        except ValueError:
            print(f"\n{Colors.FAIL}❌ Error: Numeric input required for mileage.{Colors.ENDC}")
            return

        # Handle zero or negative miles
        if miles_driven <= 0:
             print(f"\n{Colors.FAIL}❌ Error: Ending mileage must be greater than starting mileage.{Colors.ENDC}")
             return

        # 3. Financials
        try:
            print(f"\n{Colors.NEON_GREEN}➜ {Colors.BOLD}Financial Entry{Colors.ENDC}")
            earnings = float(input(f"  {Colors.WHITE}Gross Earnings ($):{Colors.ENDC} "))
            gas_spent = float(input(f"  {Colors.WHITE}Gas Expense    ($):{Colors.ENDC} "))
        except ValueError:
            print(f"\n{Colors.FAIL}❌ Error: Numeric input required for financials.{Colors.ENDC}")
            return

        # 4. Calculations
        # Tax deduction estimate based on mileage
        mileage_deduction = miles_driven * self.standard_mileage_rate
        net_profit = earnings - gas_spent

        # Store data
        entry = {
            "date": date,
            "app": app_name,
            "miles": miles_driven,
            "earnings": earnings,
            "gas": gas_spent,
            "deduction": mileage_deduction,
            "net": net_profit
        }
        
        self.logs.append(entry)
        self.display_summary(entry)
        self.save_to_csv()

    def display_summary(self, entry):
        print(f"\n{Colors.NEON_GREEN}✅ SUCCESS: SESSION RECORDED{Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}────────────────────────────────────────{Colors.ENDC}")
        print(f"  {Colors.BOLD}Platform:{Colors.ENDC}  {Colors.NEON_CYAN}{entry['app']}{Colors.ENDC}")
        print(f"  {Colors.BOLD}Distance:{Colors.ENDC}  {Colors.WHITE}{entry['miles']:.1f} miles{Colors.ENDC}")
        print(f"  {Colors.BOLD}Net Profit:{Colors.ENDC} {Colors.NEON_GREEN}${entry['net']:.2f}{Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}────────────────────────────────────────{Colors.ENDC}")

    def show_totals(self):
        if not self.logs:
            print(f"{Colors.WARNING}No data recorded yet.{Colors.ENDC}")
            return

        total_net = sum(log["net"] for log in self.logs)
        total_miles = sum(log["miles"] for log in self.logs)
        total_earnings = sum(log["earnings"] for log in self.logs)
        total_gas = sum(log["gas"] for log in self.logs)
        total_deduction = sum(log.get("deduction", 0) for log in self.logs)
        avg_per_mile = total_net / total_miles if total_miles > 0 else 0
        
        print(f"\n{Colors.BOLD}{Colors.OKCYAN}  📊 PERFORMANCE DASHBOARD  {Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}╔══════════════════════════════════════════╗{Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}║{Colors.ENDC} {Colors.BOLD}{Colors.WHITE}Lifetime Statistics{Colors.ENDC}                      {Colors.DARK_GRAY}║{Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}╠══════════════════════════════════════════╣{Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}║{Colors.ENDC} Gross Income:    {Colors.OKCYAN}${total_earnings:>12.2f}{Colors.ENDC}      {Colors.DARK_GRAY}║{Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}║{Colors.ENDC} Gas Expenses:    {Colors.MAGENTA}${total_gas:>12.2f}{Colors.ENDC}      {Colors.DARK_GRAY}║{Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}║{Colors.ENDC} Tax Deduction:   {Colors.WARNING}${total_deduction:>12.2f}{Colors.ENDC}      {Colors.DARK_GRAY}║{Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}║{Colors.ENDC} {Colors.DARK_GRAY}────────────────────────────────────────{Colors.ENDC} {Colors.DARK_GRAY}║{Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}║{Colors.ENDC} {Colors.BOLD}Net Profit:      {Colors.NEON_GREEN}${total_net:>12.2f}{Colors.ENDC}{Colors.BOLD}      {Colors.DARK_GRAY}║{Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}║{Colors.ENDC} Total Distance:  {Colors.OKCYAN}{total_miles:>12.1f}{Colors.ENDC} miles  {Colors.DARK_GRAY}║{Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}║{Colors.ENDC} Avg Profit/Mile: {Colors.NEON_GOLD}${avg_per_mile:>12.2f}{Colors.ENDC} /mi   {Colors.DARK_GRAY}║{Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}╚══════════════════════════════════════════╝{Colors.ENDC}")

    def delete_log(self):
        if not self.logs:
            print(f"\n{Colors.WARNING}No logs to delete.{Colors.ENDC}")
            return
        
        self.display_all_logs()
        try:
            idx = int(input(f"\n{Colors.NEON_CYAN}Enter row # to delete (0 to cancel): {Colors.ENDC}"))
            if idx == 0:
                return
            if 1 <= idx <= len(self.logs):
                removed = self.logs.pop(idx - 1)
                print(f"{Colors.NEON_GREEN}✅ Successfully deleted log for {removed['app']}{Colors.ENDC}")
                self.save_to_csv()
            else:
                print(f"{Colors.NEON_PINK}❌ Invalid row number.{Colors.ENDC}")
        except ValueError:
            print(f"{Colors.NEON_PINK}❌ Please enter a valid number.{Colors.ENDC}")

    def display_all_logs(self):
        if not self.logs:
            print(f"\n{Colors.WARNING}No logs found.{Colors.ENDC}")
            return
        
        print(f"\n{Colors.BOLD}{Colors.MAGENTA}--- 📜 ACTIVITY HISTORY ---{Colors.ENDC}")
        header = f"{'#':<3} │ {'Date':<17} │ {'Platform':<15} │ {'Miles':<6} │ {'Net':<10} │ {'Tax'}"
        print(f"{Colors.BOLD}{Colors.WHITE}{header}{Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}────┼───────────────────┼─────────────────┼────────┼────────────┼────────{Colors.ENDC}")
        for i, log in enumerate(self.logs, 1):
            net_color = Colors.NEON_GREEN if log['net'] >= 0 else Colors.MAGENTA
            print(f"{Colors.DARK_GRAY}{i:<3} │{Colors.ENDC} {Colors.WHITE}{log['date']:<17}{Colors.ENDC} {Colors.DARK_GRAY}│{Colors.ENDC} {Colors.OKCYAN}{log['app']:<15}{Colors.ENDC} {Colors.DARK_GRAY}│{Colors.ENDC} {Colors.WHITE}{log['miles']:<6.1f}{Colors.ENDC} {Colors.DARK_GRAY}│{Colors.ENDC} {net_color}${log['net']:<9.2f}{Colors.ENDC} {Colors.DARK_GRAY}│{Colors.ENDC} {Colors.WARNING}${log.get('deduction', 0):>6.2f}{Colors.ENDC}")

if __name__ == "__main__":
    # Enable ANSI escape sequences on Windows if needed (though modern Windows handles them)
    if os.name == 'nt':
        os.system('color')
    
    tracker = GigTracker()
    
    BANNER = f"""
{Colors.OKCYAN}    ╔══════════════════════════════════════════════════════════╗
    ║                                                          ║
    ║   {Colors.BOLD}{Colors.MAGENTA}    ██████╗ ███╗   ███╗    ████████╗██████╗  █████╗  ██████╗   {Colors.ENDC}{Colors.OKCYAN}║
    ║   {Colors.BOLD}{Colors.MAGENTA}   ██╔════╝ ████╗ ████║    ╚══██╔══╝██╔══██╗██╔══██╗██╔════╝   {Colors.ENDC}{Colors.OKCYAN}║
    ║   {Colors.BOLD}{Colors.MAGENTA}   ██║  ███╗██╔████╔██║       ██║   ██████╔╝███████║██║        {Colors.ENDC}{Colors.OKCYAN}║
    ║   {Colors.BOLD}{Colors.MAGENTA}   ██║   ██║██║╚██╔╝██║       ██║   ██╔══██╗██╔══██║██║        {Colors.ENDC}{Colors.OKCYAN}║
    ║   {Colors.BOLD}{Colors.MAGENTA}   ╚██████╔╝██║ ╚═╝ ██║       ██║   ██║  ██║██║  ██║╚██████╗   {Colors.ENDC}{Colors.OKCYAN}║
    ║   {Colors.BOLD}{Colors.MAGENTA}    ╚═════╝ ╚═╝     ╚═╝       ╚═╝   ╚═╝  ╚═╝╚═╝  ╚═╝ ╚═════╝   {Colors.ENDC}{Colors.OKCYAN}║
    ║                                                          ║
    ║   {Colors.NEON_GREEN}           >>> PROFESSIONAL GM TRACKER <<<              {Colors.ENDC}{Colors.OKCYAN}║
    ╚══════════════════════════════════════════════════════════╝{Colors.ENDC}
    """
    print(BANNER)

    while True:
        print(f"\n{Colors.BOLD}{Colors.OKCYAN}⚡ MAIN NAVIGATION{Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}────────────────────────────────────────{Colors.ENDC}")
        print(f"  {Colors.NEON_GREEN}1.{Colors.ENDC} {Colors.WHITE}Log New Work Session{Colors.ENDC}")
        print(f"  {Colors.NEON_GOLD}2.{Colors.ENDC} {Colors.WHITE}Performance Dashboard{Colors.ENDC}")
        print(f"  {Colors.OKBLUE}3.{Colors.ENDC} {Colors.WHITE}Activity History{Colors.ENDC}")
        print(f"  {Colors.WARNING}4.{Colors.ENDC} {Colors.WHITE}Manage Records{Colors.ENDC}")
        print(f"  {Colors.FAIL}5.{Colors.ENDC} {Colors.WHITE}Exit System{Colors.ENDC}")
        print(f"{Colors.DARK_GRAY}────────────────────────────────────────{Colors.ENDC}")
        cmd = input(f"{Colors.OKCYAN}Select Action ➜ {Colors.ENDC}")
        
        if cmd == "1":
            tracker.log_session()
        elif cmd == "2":
            tracker.show_totals()
        elif cmd == "3":
            tracker.display_all_logs()
        elif cmd == "4":
            tracker.delete_log()
        elif cmd == "5":
            print(f"{Colors.OKBLUE}Goodbye!{Colors.ENDC}")
            break
        else:
            print(f"{Colors.FAIL}Invalid choice.{Colors.ENDC}")
