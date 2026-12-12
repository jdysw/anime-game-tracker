import FullCalendar from "@fullcalendar/react";
import dayGridPlugin from "@fullcalendar/daygrid";
import zhCn from "@fullcalendar/core/locales/zh-cn";
import type { CalendarOptions } from "@fullcalendar/core";

export default function MonthCalendar(props: CalendarOptions) {
  return <FullCalendar {...props} plugins={[dayGridPlugin]} locale={zhCn} />;
}
