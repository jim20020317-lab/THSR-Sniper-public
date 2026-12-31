import React, { useMemo, useState } from 'react';
import { useForm } from 'react-hook-form';
import { useMutation, useQuery } from 'react-query';
import { toast } from 'react-toastify';
import { useNavigate } from 'react-router-dom';
import { thsrApi } from '@/services/api';
import { StationInfo, TimeSlotInfo, THSRInfo, BookingFormData, TimetableTrain } from '@/types';
import LoadingSpinner from '@/components/ui/LoadingSpinner';

interface BookingFormProps {
  stations: StationInfo[];
  timeSlots: TimeSlotInfo[];
  thsrInfo: THSRInfo | null | undefined;
}

const TIME_TOLERANCE_OPTIONS = [
  { value: 0.5, label: '+30 分鐘（預設）' },
  { value: 1, label: '+1 小時' },
  { value: 1.5, label: '+1.5 小時' },
  { value: 2, label: '+2 小時' },
  { value: 3, label: '+3 小時' },
  { value: 4, label: '+4 小時' },
  { value: 6, label: '+6 小時' },
  { value: 24, label: '不限制（查詢結果內最早班次）' },
];

const formatMinutesToHHMM = (totalMinutes: number): string => {
  const clamped = Math.max(0, Math.min(23 * 60 + 59, Math.round(totalMinutes)));
  const hours = Math.floor(clamped / 60);
  const minutes = clamped % 60;
  return `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}`;
};

const parseHHMMToMinutes = (hhmm: string | undefined | null): number | null => {
  if (!hhmm) return null;
  const match = hhmm.trim().match(/^(\d{1,2}):(\d{2})$/);
  if (!match) return null;
  return Number(match[1]) * 60 + Number(match[2]);
};

const normalizeTrainKey = (raw: string): string => {
  const num = Number(raw);
  return Number.isNaN(num) ? raw.trim() : String(num);
};

const getDiscountBadgeClass = (discount: string): string => {
  if (discount.includes('5折') && !discount.includes('75') && !discount.includes('65') && !discount.includes('85')) {
    return 'bg-rog-success/20 text-rog-success border border-rog-success/40';
  }
  if (discount.includes('75')) {
    return 'bg-sky-500/20 text-sky-300 border border-sky-400/40';
  }
  if (discount.includes('88')) {
    return 'bg-rog-warning/20 text-rog-warning border border-rog-warning/40';
  }
  return 'bg-rog-info/20 text-rog-info border border-rog-info/40';
};

const parseTrainNumbersInput = (raw: string | undefined): { numbers: string[]; invalid: string[] } => {
  if (!raw || !raw.trim()) {
    return { numbers: [], invalid: [] };
  }
  const tokens = raw
    .trim()
    .split(/[\s,，、;/]+/)
    .filter(Boolean);
  const numbers: string[] = [];
  const invalid: string[] = [];
  const seen = new Set<string>();
  for (const token of tokens) {
    if (!/^\d{1,4}$/.test(token) || Number(token) <= 0) {
      invalid.push(token);
      continue;
    }
    const norm = String(Number(token));
    if (!seen.has(norm)) {
      seen.add(norm);
      numbers.push(norm);
    }
  }
  return { numbers, invalid };
};

const getTimeRangeHint = (
  departureTime: number | string | undefined,
  timeToleranceHours: number | string | undefined,
  timeSlots: TimeSlotInfo[],
  trainIndex: number | string | undefined,
  parsedTrainNumbers: string[]
): string => {
  if (parsedTrainNumbers.length > 0) {
    return '上方出發時間與容許範圍僅作下方班次篩選；搶票將直接鎖定指定車次';
  }
  if (trainIndex && Number(trainIndex) > 0) {
    return '已指定車次順序索引，將略過往後容許時間';
  }
  if (!departureTime) {
    return '指定出發時間後套用此範圍';
  }
  const slot = timeSlots.find((s) => s.id === Number(departureTime));
  if (!slot) {
    return '';
  }
  const tolerance = Number(timeToleranceHours) || 0.5;
  if (tolerance >= 24) {
    return `不限往後時間，優先搶 ${slot.formatted_time}（含）之後最早的有票班次`;
  }
  const [hStr, mStr] = slot.formatted_time.split(':');
  const baseMinutes = Number(hStr) * 60 + Number(mStr);
  if (Number.isNaN(baseMinutes)) {
    return '';
  }
  const deltaMinutes = tolerance * 60;
  const endStr = formatMinutesToHHMM(baseMinutes + deltaMinutes);
  return `可搶區間：${slot.formatted_time} ～ ${endStr}（優先最早班次，不會提早）`;
};

const getTrainNumbersHint = (
  parsed: { numbers: string[]; invalid: string[] }
): string => {
  if (parsed.invalid.length > 0) {
    return `無效的車次號碼：${parsed.invalid.join(', ')}（請輸入 1～4 位數字，如 817 或 1321）`;
  }
  if (parsed.numbers.length === 0) {
    return '留空則依出發時間與容許範圍自動搶票；亦可點選下方班次或輸入多個車次（如 817, 621）';
  }
  if (parsed.numbers.length === 1) {
    return `將直接向高鐵鎖定車次 ${parsed.numbers[0]}（不需填出發時間，絕不誤訂其他班次）`;
  }
  return `依序優先搶：${parsed.numbers.join(' → ')}（系統會自動依各班次發車時間查詢，不會改動上方出發時間）`;
};

const BookingForm: React.FC<BookingFormProps> = ({ stations, timeSlots, thsrInfo }) => {
  const navigate = useNavigate();
  // Temporarily hide booking mode selection, use only scheduled booking
  const [bookingMode] = useState<'immediate' | 'scheduled'>('scheduled');
  const [showAllCollegeTrains, setShowAllCollegeTrains] = useState(false);
  const [adultTimetableExpanded, setAdultTimetableExpanded] = useState(false);
  const [adultTimetableScope, setAdultTimetableScope] = useState<'window' | 'all'>('window');
  
  const {
    register,
    handleSubmit,
    watch,
    setValue,
    formState: { errors },
  } = useForm<BookingFormData>({
    defaultValues: {
      fromStation: 1,
      toStation: 2,
      date: new Date().toISOString().split('T')[0],
      adultCount: 1,
      studentCount: 0,
      childCount: 0,
      seniorCount: 0,
      disabledCount: 0,
      seatPreference: 0,
      classType: 0,
      timeToleranceHours: 0.5,
      trainNumbers: '',
      useOCR: true,
      intervalMinutes: 5,
    },
    mode: 'onChange', // Enable real-time validation
  });

  // Watch form values
  const adultCount = watch('adultCount');
  const studentCount = watch('studentCount');
  const childCount = watch('childCount');
  const seniorCount = watch('seniorCount');
  const disabledCount = watch('disabledCount');
  const fromStation = watch('fromStation');
  const toStation = watch('toStation');
  const dateValue = watch('date');
  const classType = watch('classType');
  const departureTime = watch('departureTime');
  const timeToleranceHours = watch('timeToleranceHours');
  const trainNumbersRaw = watch('trainNumbers');
  const trainIndex = watch('trainIndex');
  const parsedTrainNumbers = parseTrainNumbersInput(trainNumbersRaw);

  const fromStationNum = Number(fromStation) || 0;
  const toStationNum = Number(toStation) || 0;
  const studentTicketsNum = Number(studentCount) || 0;
  const classTypeNum = Number(classType) || 0;
  const hasStudentTicket = studentTicketsNum > 0;
  const isBusinessWithStudent = hasStudentTicket && classTypeNum === 1;
  const normalizedDate = dateValue ? dateValue.replace(/-/g, '/') : '';
  const canQueryTimetable =
    fromStationNum >= 1 &&
    toStationNum >= 1 &&
    fromStationNum !== toStationNum &&
    /^\d{4}\/\d{2}\/\d{2}$/.test(normalizedDate);

  // Query THSR daily timetable once per (from, to, date); all time/train filtering happens instantly client-side
  const {
    data: timetableData,
    isLoading: timetableLoading,
    isError: timetableQueryError,
    refetch: refetchTimetable,
  } = useQuery(
    ['timetable', fromStationNum, toStationNum, normalizedDate],
    () =>
      thsrApi.getTimetable({
        from_station: fromStationNum,
        to_station: toStationNum,
        date: normalizedDate,
      }),
    {
      enabled: canQueryTimetable,
      staleTime: 10 * 60 * 1000,
      retry: 1,
    }
  );

  const timetableAnalysis = useMemo(() => {
    const trains = timetableData?.trains || [];
    const collegeTrains = trains.filter((t) => Boolean(t.college_discount));
    const trainsByKey = new Map<string, TimetableTrain>();
    trains.forEach((t) => trainsByKey.set(normalizeTrainKey(t.train_no), t));

    const selectedSlot = departureTime
      ? timeSlots.find((s) => s.id === Number(departureTime))
      : undefined;
    const startMin = selectedSlot ? parseHHMMToMinutes(selectedSlot.formatted_time) : null;
    const tol = Number(timeToleranceHours) || 0.5;
    const endMin = startMin !== null && tol < 24 ? startMin + Math.round(tol * 60) : null;

    let windowLabel = '全日';
    if (selectedSlot) {
      windowLabel =
        endMin !== null
          ? `${selectedSlot.formatted_time} ～ ${formatMinutesToHHMM(endMin)}`
          : `${selectedSlot.formatted_time} 起`;
    }

    const windowTrains =
      startMin !== null
        ? trains.filter((t) => {
            const dep = parseHHMMToMinutes(t.departure_time);
            if (dep === null) return false;
            if (dep < startMin) return false;
            if (endMin !== null && dep > endMin) return false;
            return true;
          })
        : trains;

    const windowCollegeTrains = windowTrains.filter((t) => Boolean(t.college_discount));
    const selectedTrainKeys = new Set(parsedTrainNumbers.numbers);
    const selectedTrainOrder = new Map<string, number>();
    parsedTrainNumbers.numbers.forEach((key, idx) => {
      selectedTrainOrder.set(key, idx + 1);
    });

    const missingTrainNumbers: string[] = [];
    const nonCollegeTrainNumbers: string[] = [];
    let matchedCollegeTrains: TimetableTrain[] = [];

    if (parsedTrainNumbers.numbers.length > 0) {
      parsedTrainNumbers.numbers.forEach((key) => {
        const tr = trainsByKey.get(key);
        if (!tr) {
          missingTrainNumbers.push(key);
        } else if (!tr.college_discount) {
          nonCollegeTrainNumbers.push(tr.train_no);
        } else {
          matchedCollegeTrains.push(tr);
        }
      });
    } else if (startMin !== null && trainIndex && Number(trainIndex) > 0) {
      matchedCollegeTrains = collegeTrains.filter((t) => {
        const dep = parseHHMMToMinutes(t.departure_time);
        return dep !== null && dep >= startMin;
      });
    } else {
      matchedCollegeTrains = windowCollegeTrains;
    }

    // Stable list of selectable college trains for the current window (never shrinks when user clicks a chip!)
    const windowOrSelectedCollegeTrains = (() => {
      if (windowCollegeTrains.length === 0) {
        return collegeTrains;
      }
      const map = new Map<string, TimetableTrain>();
      windowCollegeTrains.forEach((t) => map.set(normalizeTrainKey(t.train_no), t));
      matchedCollegeTrains.forEach((t) => map.set(normalizeTrainKey(t.train_no), t));
      return Array.from(map.values()).sort(
        (a, b) => (parseHHMMToMinutes(a.departure_time) || 0) - (parseHHMMToMinutes(b.departure_time) || 0)
      );
    })();

    // Highlight nearest college trains (closest earlier + closest later) when time window is set
    const nearestCollegeTrainNos = new Set<string>();
    if (startMin !== null && collegeTrains.length > 0) {
      const earlier = collegeTrains.filter((t) => {
        const dep = parseHHMMToMinutes(t.departure_time);
        return dep !== null && dep < startMin;
      });
      const laterCutoff = endMin !== null ? endMin : startMin;
      const later = collegeTrains.filter((t) => {
        const dep = parseHHMMToMinutes(t.departure_time);
        return dep !== null && dep > laterCutoff;
      });
      if (earlier.length > 0) {
        nearestCollegeTrainNos.add(earlier[earlier.length - 1].train_no);
      }
      if (later.length > 0) {
        nearestCollegeTrainNos.add(later[0].train_no);
      }
    }

    const timetableAvailable = Boolean(timetableData?.timetable_available && !timetableData?.error && !timetableQueryError);
    let studentBlockReason: string | null = null;
    if (isBusinessWithStudent) {
      studentBlockReason = '大學生優惠票僅適用於標準車廂，請將車廂類型改回「標準車廂」';
    } else if (hasStudentTicket && timetableAvailable) {
      if (parsedTrainNumbers.numbers.length > 0) {
        if (missingTrainNumbers.length > 0) {
          studentBlockReason = `指定車次 ${missingTrainNumbers.join(', ')} 在 ${normalizedDate} 查無行駛班次`;
        } else if (nonCollegeTrainNumbers.length > 0) {
          studentBlockReason = `指定車次 ${nonCollegeTrainNumbers.join(', ')} 無大學生優惠，請移除或改選有優惠的班次`;
        } else if (matchedCollegeTrains.length === 0) {
          studentBlockReason = '指定車次均無大學生優惠';
        }
      } else if (matchedCollegeTrains.length === 0) {
        if (collegeTrains.length === 0) {
          studentBlockReason = `${normalizedDate} 全日此區間皆無大學生優惠車次`;
        } else {
          studentBlockReason = `${windowLabel} 區間內無任何大學生優惠車次，請調整時段或點選下方有優惠的班次`;
        }
      }
    }

    return {
      trains,
      collegeTrains,
      windowCollegeTrains,
      windowOrSelectedCollegeTrains,
      trainsByKey,
      windowTrains,
      windowLabel,
      selectedTrainKeys,
      selectedTrainOrder,
      matchedCollegeTrains,
      missingTrainNumbers,
      nonCollegeTrainNumbers,
      nearestCollegeTrainNos,
      timetableAvailable,
      studentBlockReason,
    };
  }, [
    timetableData,
    timetableQueryError,
    departureTime,
    timeSlots,
    timeToleranceHours,
    parsedTrainNumbers.numbers,
    trainIndex,
    isBusinessWithStudent,
    hasStudentTicket,
    normalizedDate,
  ]);

  const handleToggleTrainChip = (train: TimetableTrain, fromFullDayList = false) => {
    const targetKey = normalizeTrainKey(train.train_no);
    const existingDisplayList: string[] = [];
    const seen = new Set<string>();

    // Preserve existing valid train numbers in their display form (4-digit if known in timetable)
    parsedTrainNumbers.numbers.forEach((key) => {
      if (seen.has(key)) return;
      seen.add(key);
      const found = timetableAnalysis.trainsByKey.get(key);
      existingDisplayList.push(found ? found.train_no : key);
    });

    const isSelected = seen.has(targetKey);
    const nextList = isSelected
      ? existingDisplayList.filter((item) => normalizeTrainKey(item) !== targetKey)
      : [...existingDisplayList, train.train_no];

    if (nextList.length > 10) {
      toast.error('最多只能指定 10 個候選車次');
      return;
    }

    // Never mutate departureTime or timeToleranceHours when toggling train chips.
    if (fromFullDayList && nextList.length > 0) {
      setShowAllCollegeTrains(true);
    }

    setValue('trainNumbers', nextList.join(', '), { shouldValidate: true, shouldDirty: true });
  };

  const handleSelectAllWindowCollegeTrains = () => {
    const candidates = timetableAnalysis.windowCollegeTrains.slice(0, 10);
    if (candidates.length === 0) return;
    const nextList = candidates.map((t) => t.train_no);
    setValue('trainNumbers', nextList.join(', '), { shouldValidate: true, shouldDirty: true });
    if (timetableAnalysis.windowCollegeTrains.length > 10) {
      toast.info('已自動選取區間內前 10 班大學生優惠車次（單一排程上限為 10 班）');
    }
  };

  const handleClearTrainNumbers = () => {
    setValue('trainNumbers', '', { shouldValidate: true, shouldDirty: true });
  };

  // Immediate booking mutation
  const immediateBookingMutation = useMutation(thsrApi.immediateBooking, {
    onSuccess: (response) => {
      if (response.success) {
        const details = response.booking_details;
        const trainSummary = details?.train_no
          ? `｜車次 ${details.train_no}${details.departure_time ? ` (${details.departure_time}${details.arrival_time ? `→${details.arrival_time}` : ''})` : ''}`
          : '';
        toast.success(`訂票成功！PNR代碼：${response.pnr_code}${trainSummary}`);
        navigate('/tasks');
      } else {
        toast.error(`訂票失敗：${response.message}`);
      }
    },
    onError: (error: any) => {
      toast.error(`訂票失敗：${error.message}`);
    },
  });

  // Scheduled booking mutation
  const scheduledBookingMutation = useMutation(thsrApi.scheduleBooking, {
    onSuccess: (response) => {
      if (response.success) {
        toast.success(`排程訂票已建立！任務ID：${response.task_id}`);
        navigate('/tasks');
      } else {
        toast.error(`建立排程失敗：${response.message}`);
      }
    },
    onError: (error: any) => {
      toast.error(`建立排程失敗：${error.message}`);
    },
  });

  const onSubmit = (data: BookingFormData) => {
    // Validate THSR personal info
    if (!thsrInfo?.personal_id) {
      toast.error('請先在個人設定中設定身分證字號');
      return;
    }

    // Validate ticket counts with proper number conversion
    const adultTickets = Number(data.adultCount) || 0;
    const studentTickets = Number(data.studentCount) || 0;
    const childTickets = Number(data.childCount) || 0;
    const seniorTickets = Number(data.seniorCount) || 0;
    const disabledTickets = Number(data.disabledCount) || 0;
    
    const totalTickets = adultTickets + studentTickets + childTickets + seniorTickets + disabledTickets;
    
    // console.log('Ticket validation:', {
    //   adult: adultTickets,
    //   student: studentTickets,
    //   child: childTickets,
    //   senior: seniorTickets,
    //   disabled: disabledTickets,
    //   total: totalTickets
    // });
    
    if (totalTickets === 0) {
      toast.error('請至少選擇一張票');
      return;
    }

    if (totalTickets > 10) {
      toast.error(`總票數不能超過10張 (目前選擇了 ${totalTickets} 張)`);
      return;
    }

    // Validate stations
    if (data.fromStation === data.toStation) {
      toast.error('出發站和到達站不能相同');
      return;
    }

    // Validate date
    const selectedDate = new Date(data.date);
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    
    if (selectedDate < today) {
      toast.error('不能選擇過去的日期');
      return;
    }

    // Validate scheduled booking parameters
    if (bookingMode === 'scheduled') {
      if (!data.intervalMinutes || data.intervalMinutes < 1) {
        toast.error('執行間隔時間必須至少為1分鐘');
        return;
      }
      
      if (data.maxAttempts && data.maxAttempts < 1) {
        toast.error('最大嘗試次數必須至少為1次');
        return;
      }
    }

    // Validate target train numbers if provided
    const parsedTrains = parseTrainNumbersInput(data.trainNumbers);
    if (parsedTrains.invalid.length > 0) {
      toast.error(`車次號碼格式錯誤：${parsedTrains.invalid.join(', ')}（請輸入 1～4 位數字）`);
      return;
    }
    if (parsedTrains.numbers.length > 10) {
      toast.error('最多只能指定 10 個候選車次');
      return;
    }

    // Validate student ticket eligibility (hard-block when confirmed no eligible college trains)
    if (timetableAnalysis.studentBlockReason) {
      toast.error(timetableAnalysis.studentBlockReason);
      return;
    }

    // Validate THSR info exists
    if (!thsrInfo?.personal_id) {
      console.error('Personal ID is missing in THSR info');
      return;
    }

    const bookingData = {
      from_station: Number(data.fromStation),
      to_station: Number(data.toStation),
      date: data.date.replace(/-/g, '/'),
      personal_id: thsrInfo.personal_id,
      use_membership: thsrInfo.use_membership,
      ...(adultTickets > 0 && { adult_cnt: adultTickets }),
      ...(studentTickets > 0 && { student_cnt: studentTickets }),
      ...(childTickets > 0 && { child_cnt: childTickets }),
      ...(seniorTickets > 0 && { senior_cnt: seniorTickets }),
      ...(disabledTickets > 0 && { disabled_cnt: disabledTickets }),
      ...(data.departureTime && {
        time: Number(data.departureTime),
        time_tolerance_hours: Number(data.timeToleranceHours) || 0.5,
      }),
      ...(parsedTrains.numbers.length > 0 && { train_numbers: parsedTrains.numbers }),
      ...(data.trainIndex && { train_index: Number(data.trainIndex) }),
      seat_prefer: Number(data.seatPreference),
      class_type: Number(data.classType),
      no_ocr: !data.useOCR,
    };

    if (bookingMode === 'immediate') {
      immediateBookingMutation.mutate(bookingData);
    } else {
      const scheduledData = {
        ...bookingData,
        interval_minutes: Number(data.intervalMinutes),
        max_attempts: data.maxAttempts ? Number(data.maxAttempts) : undefined,
      };
      scheduledBookingMutation.mutate(scheduledData);
    }
  };

  const isSubmitting = immediateBookingMutation.isLoading || scheduledBookingMutation.isLoading;

  return (
    <form onSubmit={handleSubmit(onSubmit)} className="space-y-6">
      {/* Booking Mode Selection - Temporarily Hidden */}
      {/* 
      <div className="rog-card">
        <div className="rog-card-header">
          <h3 className="rog-card-title">
            <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
            訂票模式
          </h3>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <label className={`cursor-pointer p-4 border-2 rounded-lg transition-all ${
            bookingMode === 'immediate' 
              ? 'border-rog-primary bg-rog-primary/10' 
              : 'border-gray-700 hover:border-gray-600'
          }`}>
            <div className="flex items-center gap-3">
              <input
                type="radio"
                name="bookingMode"
                value="immediate"
                checked={bookingMode === 'immediate'}
                onChange={(e) => setBookingMode(e.target.value as 'immediate')}
                className="w-4 h-4 text-rog-primary"
              />
              <div>
                <h4 className="font-semibold text-text-primary">立即訂票</h4>
                <p className="text-sm text-text-muted">執行一次訂票嘗試</p>
              </div>
            </div>
          </label>

          <label className={`cursor-pointer p-4 border-2 rounded-lg transition-all ${
            bookingMode === 'scheduled' 
              ? 'border-rog-primary bg-rog-primary/10' 
              : 'border-gray-700 hover:border-gray-600'
          }`}>
            <div className="flex items-center gap-3">
              <input
                type="radio"
                name="bookingMode"
                value="scheduled"
                checked={bookingMode === 'scheduled'}
                onChange={(e) => setBookingMode(e.target.value as 'scheduled')}
                className="w-4 h-4 text-rog-primary"
              />
              <div>
                <h4 className="font-semibold text-text-primary">排程訂票</h4>
                <p className="text-sm text-text-muted">定期重複嘗試訂票</p>
              </div>
            </div>
          </label>
        </div>
      </div>
      */}

      {/* Basic Booking Information */}
      <div className="rog-card">
        <div className="rog-card-header">
          <h3 className="rog-card-title">
            <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M17.657 16.657L13.414 20.9a1.998 1.998 0 01-2.827 0l-4.244-4.243a8 8 0 1111.314 0z" />
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 11a3 3 0 11-6 0 3 3 0 016 0z" />
            </svg>
            行程資訊
          </h3>
        </div>

        <div className="form-grid">
          {/* From Station */}
          <div className="form-group">
            <label htmlFor="fromStation" className="form-label">出發站</label>
            <select
              {...register('fromStation', { required: '請選擇出發站' })}
              id="fromStation"
              className="rog-select"
            >
              {stations.map((station) => (
                <option key={station.id} value={station.id}>
                  {station.name}
                </option>
              ))}
            </select>
          </div>

          {/* To Station */}
          <div className="form-group">
            <label htmlFor="toStation" className="form-label">到達站</label>
            <select
              {...register('toStation', { 
                required: '請選擇到達站',
                validate: value => value !== fromStation || '出發站和到達站不能相同'
              })}
              id="toStation"
              className="rog-select"
            >
              {stations.map((station) => (
                <option key={station.id} value={station.id}>
                  {station.name}
                </option>
              ))}
            </select>
            {errors.toStation && (
              <p className="text-rog-danger text-sm mt-1">{errors.toStation.message}</p>
            )}
          </div>

          {/* Date */}
          <div className="form-group">
            <label htmlFor="date" className="form-label">出發日期</label>
            <input
              {...register('date', { 
                required: '請選擇出發日期',
                validate: value => {
                  const selectedDate = new Date(value);
                  const today = new Date();
                  today.setHours(0, 0, 0, 0);
                  return selectedDate >= today || '不能選擇過去的日期';
                }
              })}
              type="date"
              id="date"
              className="rog-input"
            />
            {errors.date && (
              <p className="text-rog-danger text-sm mt-1">{errors.date.message}</p>
            )}
          </div>

          {/* Departure Time */}
          <div className="form-group">
            <label htmlFor="departureTime" className="form-label">出發時間（選填）</label>
            <select
              {...register('departureTime')}
              id="departureTime"
              className="rog-select"
            >
              <option value="">不指定時間</option>
              {timeSlots.map((slot) => (
                <option key={slot.id} value={slot.id}>
                  {slot.formatted_time} ({slot.time})
                </option>
              ))}
            </select>
          </div>

          {/* Time Tolerance */}
          <div className="form-group">
            <label htmlFor="timeToleranceHours" className="form-label">往後容許時間</label>
            <select
              {...register('timeToleranceHours', { valueAsNumber: true })}
              id="timeToleranceHours"
              className="rog-select"
            >
              {TIME_TOLERANCE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
            <p className="text-text-muted text-xs mt-1">
              {getTimeRangeHint(departureTime, timeToleranceHours, timeSlots, trainIndex, parsedTrainNumbers.numbers)}
            </p>
          </div>

          {/* Target Train Numbers */}
          <div className="form-group">
            <label htmlFor="trainNumbers" className="form-label">指定車次號碼（選填）</label>
            <input
              {...register('trainNumbers', {
                validate: (value) => {
                  const parsed = parseTrainNumbersInput(value);
                  if (parsed.invalid.length > 0) {
                    return `無效車次：${parsed.invalid.join(', ')}（需為 1～4 位數字）`;
                  }
                  if (parsed.numbers.length > 10) {
                    return '最多指定 10 個候選車次';
                  }
                  return true;
                },
              })}
              type="text"
              id="trainNumbers"
              className="rog-input"
              placeholder="例如 817 或 817, 621"
            />
            {errors.trainNumbers ? (
              <p className="text-rog-danger text-xs mt-1">{errors.trainNumbers.message}</p>
            ) : (
              <p className="text-xs mt-1 text-text-muted">
                {getTrainNumbersHint(parsedTrainNumbers)}
              </p>
            )}
          </div>
        </div>

        {/* Live Timetable & College Student Discount Preview Panel */}
        {canQueryTimetable && (
          <div className="mt-5">
            {hasStudentTicket ? (
              timetableLoading ? (
                <div className="flex items-center gap-3 p-4 rounded-lg bg-bg-input border border-gray-700 text-sm text-text-secondary">
                  <LoadingSpinner size="small" />
                  <span>正在查詢 {normalizedDate} 高鐵官方大學生優惠班次表...</span>
                </div>
              ) : !timetableAnalysis.timetableAvailable ? (
                <div className="p-4 rounded-lg bg-rog-warning/10 border border-rog-warning/35">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-rog-warning font-semibold text-sm">
                      ⚠ {normalizedDate} 尚未查到官方時刻表（可能超過公布範圍或官網暫時無回應）
                    </p>
                    <button
                      type="button"
                      onClick={() => refetchTimetable()}
                      className="text-xs px-2.5 py-1 rounded bg-bg-tertiary hover:bg-bg-input text-text-secondary border border-gray-600 transition-colors"
                    >
                      重新查詢
                    </button>
                  </div>
                  <p className="text-text-muted text-xs mt-1.5">
                    系統不會阻擋建立，您仍可先建立等待開票排程；提醒：大學生優惠僅適用於指定標準車廂班次。
                  </p>
                </div>
              ) : timetableAnalysis.studentBlockReason ? (
                <div className="p-4 rounded-lg bg-rog-danger/10 border border-rog-danger/40">
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5">
                    <p className="text-rog-danger font-semibold text-sm">
                      ✕ {timetableAnalysis.studentBlockReason}
                    </p>
                    <span className="text-xs text-text-muted">
                      {normalizedDate} 共 {timetableAnalysis.trains.length} 班 · 大學生優惠 {timetableAnalysis.collegeTrains.length} 班
                    </span>
                  </div>

                  {isBusinessWithStudent ? (
                    <div className="flex flex-wrap items-center gap-3 mt-2">
                      <span className="text-xs text-text-secondary">高鐵大學生優惠僅提供標準車廂對號座。</span>
                      <button
                        type="button"
                        onClick={() => setValue('classType', 0, { shouldValidate: true, shouldDirty: true })}
                        className="text-xs px-3 py-1 rounded bg-rog-primary hover:bg-rog-primary-dark text-white font-medium transition-colors"
                      >
                        一鍵改回標準車廂
                      </button>
                    </div>
                  ) : timetableAnalysis.collegeTrains.length > 0 ? (
                    <>
                      <div className="flex flex-wrap items-center justify-between gap-2 mt-2 mb-2">
                        <p className="text-xs text-text-secondary">
                          已禁止建立無效排程。請調整出發時間，或直接點擊下方當日大學生優惠班次一鍵鎖定
                          {timetableAnalysis.nearestCollegeTrainNos.size > 0 ? '（★ 為距原時間最近班次）' : ''}：
                        </p>
                        {parsedTrainNumbers.numbers.length > 0 && (
                          <button
                            type="button"
                            onClick={handleClearTrainNumbers}
                            className="text-xs text-text-muted hover:text-text-primary underline"
                          >
                            清除已選車次
                          </button>
                        )}
                      </div>
                      <div className="flex flex-wrap gap-2">
                        {timetableAnalysis.collegeTrains.map((train) => {
                          const key = normalizeTrainKey(train.train_no);
                          const isSelected = timetableAnalysis.selectedTrainKeys.has(key);
                          const orderNum = timetableAnalysis.selectedTrainOrder.get(key);
                          const isNearest = timetableAnalysis.nearestCollegeTrainNos.has(train.train_no);
                          return (
                            <button
                              key={train.train_no}
                              type="button"
                              onClick={() => handleToggleTrainChip(train, true)}
                              className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs border transition-all ${
                                isSelected
                                  ? 'bg-rog-success/20 border-rog-success text-white ring-1 ring-rog-success/50'
                                  : isNearest
                                  ? 'bg-bg-tertiary border-rog-warning/70 text-text-primary hover:bg-bg-input'
                                  : 'bg-bg-tertiary border-gray-600 text-text-primary hover:border-gray-400'
                              }`}
                            >
                              {isSelected ? (
                                <span className="text-rog-success font-bold">✓{orderNum ? `#${orderNum}` : ''}</span>
                              ) : (
                                isNearest && <span className="text-rog-warning font-bold">★</span>
                              )}
                              <span className="font-mono font-bold text-white">{train.train_no}</span>
                              <span className="text-text-secondary">
                                {train.departure_time}→{train.arrival_time}
                              </span>
                              {train.college_discount && (
                                <span
                                  className={`px-1.5 py-0.5 rounded-full text-[10px] font-bold ${getDiscountBadgeClass(
                                    train.college_discount
                                  )}`}
                                >
                                  {train.college_discount}
                                </span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    </>
                  ) : (
                    <p className="text-xs text-text-secondary mt-1.5">
                      本日此起訖區間高鐵未開放任何大學生優惠車次，請改選其他日期或改購一般車票。
                    </p>
                  )}
                </div>
              ) : (
                <div className="p-4 rounded-lg bg-rog-success/10 border border-rog-success/35">
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5">
                    <p className="text-rog-success font-semibold text-sm">
                      ✓{' '}
                      {parsedTrainNumbers.numbers.length > 0
                        ? `已選取 ${timetableAnalysis.matchedCollegeTrains.length} 班大學生優惠車次（依序優先搶票，點擊下方可繼續增減）`
                        : `${timetableAnalysis.windowLabel} 區間內共有 ${timetableAnalysis.windowCollegeTrains.length} 班大學生優惠車次`}
                    </p>
                    <div className="flex flex-wrap items-center gap-3">
                      <span className="text-xs text-text-muted">
                        全日大學生優惠 {timetableAnalysis.collegeTrains.length} 班
                      </span>
                      {timetableAnalysis.windowCollegeTrains.length > 1 && (
                        <button
                          type="button"
                          onClick={handleSelectAllWindowCollegeTrains}
                          className="text-xs text-rog-success hover:underline"
                        >
                          全選此區間 ({Math.min(timetableAnalysis.windowCollegeTrains.length, 10)} 班)
                        </button>
                      )}
                      {parsedTrainNumbers.numbers.length > 0 && (
                        <button
                          type="button"
                          onClick={handleClearTrainNumbers}
                          className="text-xs text-text-muted hover:text-text-primary underline"
                        >
                          清除已選車次
                        </button>
                      )}
                    </div>
                  </div>
                  <p className="text-xs text-text-secondary mb-2">
                    {parsedTrainNumbers.numbers.length > 0
                      ? '可繼續點擊其他班次加入多選（點擊已選班次可取消）；若清除所有指定車次，則自動搶區間內最早有票班次：'
                      : '留空不選即可直接搶區間內最早有票的任意大學生班次；若只想挑其中幾班（例如只搶 75 折），可點擊下方班次多選：'}
                  </p>
                  {(() => {
                    const showingFullDay =
                      showAllCollegeTrains || timetableAnalysis.windowCollegeTrains.length === 0;
                    const displayedTrains = showingFullDay
                      ? timetableAnalysis.collegeTrains
                      : timetableAnalysis.windowOrSelectedCollegeTrains;
                    return (
                      <>
                        <div className="flex flex-wrap gap-2">
                          {displayedTrains.map((train) => {
                            const key = normalizeTrainKey(train.train_no);
                            const isSelected = timetableAnalysis.selectedTrainKeys.has(key);
                            const orderNum = timetableAnalysis.selectedTrainOrder.get(key);
                            return (
                              <button
                                key={train.train_no}
                                type="button"
                                onClick={() => handleToggleTrainChip(train, showingFullDay)}
                                className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs border transition-all ${
                                  isSelected
                                    ? 'bg-rog-success/20 border-rog-success text-white ring-1 ring-rog-success/50'
                                    : 'bg-bg-tertiary border-gray-600 text-text-primary hover:border-gray-400'
                                }`}
                              >
                                {isSelected && (
                                  <span className="text-rog-success font-bold">
                                    ✓{orderNum ? `#${orderNum}` : ''}
                                  </span>
                                )}
                                <span className="font-mono font-bold text-white">{train.train_no}</span>
                                <span className="text-text-secondary">
                                  {train.departure_time}→{train.arrival_time}
                                </span>
                                {train.college_discount && (
                                  <span
                                    className={`px-1.5 py-0.5 rounded-full text-[10px] font-bold ${getDiscountBadgeClass(
                                      train.college_discount
                                    )}`}
                                  >
                                    {train.college_discount}
                                  </span>
                                )}
                              </button>
                            );
                          })}
                        </div>
                        {timetableAnalysis.windowCollegeTrains.length > 0 &&
                          timetableAnalysis.collegeTrains.length > timetableAnalysis.windowOrSelectedCollegeTrains.length && (
                            <div className="mt-2.5">
                              <button
                                type="button"
                                onClick={() => setShowAllCollegeTrains((prev) => !prev)}
                                className="text-xs text-text-muted hover:text-text-primary underline"
                              >
                                {showAllCollegeTrains
                                  ? `只顯示 ${timetableAnalysis.windowLabel} 區間內的班次`
                                  : `展開當日全部 ${timetableAnalysis.collegeTrains.length} 班大學生優惠車次`}
                              </button>
                            </div>
                          )}
                      </>
                    );
                  })()}
                </div>
              )
            ) : (
              /* Adult / Non-student mode: collapsible reference timetable */
              <div className="rounded-lg bg-bg-input/70 border border-gray-700 overflow-hidden">
                <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
                  <div className="flex items-center gap-2 text-xs text-text-secondary">
                    <span className="text-rog-info font-semibold">當日班次參考</span>
                    {timetableLoading ? (
                      <span className="text-text-muted">查詢中...</span>
                    ) : timetableAnalysis.timetableAvailable ? (
                      <span className="text-text-muted">
                        {timetableAnalysis.windowLabel} 共 {timetableAnalysis.windowTrains.length} 班（全日{' '}
                        {timetableAnalysis.trains.length} 班）
                      </span>
                    ) : (
                      <span className="text-text-muted">{normalizedDate} 尚未公布時刻表</span>
                    )}
                    {parsedTrainNumbers.numbers.length > 0 && (
                      <button
                        type="button"
                        onClick={handleClearTrainNumbers}
                        className="text-text-muted hover:text-text-primary underline ml-1"
                      >
                        清除已選車次
                      </button>
                    )}
                  </div>
                  {timetableAnalysis.timetableAvailable && (
                    <button
                      type="button"
                      onClick={() => setAdultTimetableExpanded((prev) => !prev)}
                      className="text-xs px-2.5 py-1 rounded bg-bg-tertiary hover:bg-gray-700 text-text-primary border border-gray-600 transition-colors"
                    >
                      {adultTimetableExpanded ? '收合班次表' : '展開班次表（可點選指定車次）'}
                    </button>
                  )}
                </div>

                {adultTimetableExpanded && timetableAnalysis.timetableAvailable && (
                  <div className="px-4 pb-4 pt-2 border-t border-gray-700/80">
                    <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
                      <p className="text-xs text-text-muted">
                        不需挑車可直接建立排程；點擊任一班次可快速加入／移除「指定車次號碼」：
                      </p>
                      <div className="inline-flex rounded-md bg-bg-tertiary p-0.5 border border-gray-700 text-xs">
                        <button
                          type="button"
                          onClick={() => setAdultTimetableScope('window')}
                          className={`px-2 py-0.5 rounded transition-colors ${
                            adultTimetableScope === 'window'
                              ? 'bg-rog-primary text-white'
                              : 'text-text-muted hover:text-text-primary'
                          }`}
                        >
                          時段內 ({timetableAnalysis.windowTrains.length})
                        </button>
                        <button
                          type="button"
                          onClick={() => setAdultTimetableScope('all')}
                          className={`px-2 py-0.5 rounded transition-colors ${
                            adultTimetableScope === 'all'
                              ? 'bg-rog-primary text-white'
                              : 'text-text-muted hover:text-text-primary'
                          }`}
                        >
                          全日 ({timetableAnalysis.trains.length})
                        </button>
                      </div>
                    </div>

                    {(() => {
                      const list =
                        adultTimetableScope === 'window'
                          ? timetableAnalysis.windowTrains
                          : timetableAnalysis.trains;
                      if (list.length === 0) {
                        return (
                          <p className="text-xs text-rog-warning py-2">
                            {timetableAnalysis.windowLabel} 區間內查無行駛班次，可切換「全日」檢視其他班次。
                          </p>
                        );
                      }
                      return (
                        <div className="flex flex-wrap gap-2 max-h-56 overflow-y-auto pr-1">
                          {list.map((train) => {
                            const key = normalizeTrainKey(train.train_no);
                            const isSelected = timetableAnalysis.selectedTrainKeys.has(key);
                            const orderNum = timetableAnalysis.selectedTrainOrder.get(key);
                            return (
                              <button
                                key={train.train_no}
                                type="button"
                                onClick={() => handleToggleTrainChip(train, false)}
                                className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs border transition-all ${
                                  isSelected
                                    ? 'bg-rog-success/20 border-rog-success text-white ring-1 ring-rog-success/50'
                                    : 'bg-bg-tertiary border-gray-600 text-text-primary hover:border-gray-400'
                                }`}
                              >
                                {isSelected && (
                                  <span className="text-rog-success font-bold">
                                    ✓{orderNum ? `#${orderNum}` : ''}
                                  </span>
                                )}
                                <span className="font-mono font-bold text-white">{train.train_no}</span>
                                <span className="text-text-secondary">
                                  {train.departure_time}→{train.arrival_time}
                                </span>
                                {train.early_bird_discount && (
                                  <span className="px-1.5 py-0.5 rounded-full text-[10px] font-semibold bg-purple-500/20 text-purple-300 border border-purple-400/30">
                                    早鳥{train.early_bird_discount}
                                  </span>
                                )}
                                {train.college_discount && (
                                  <span
                                    className={`px-1.5 py-0.5 rounded-full text-[10px] font-semibold ${getDiscountBadgeClass(
                                      train.college_discount
                                    )}`}
                                  >
                                    學生{train.college_discount}
                                  </span>
                                )}
                              </button>
                            );
                          })}
                        </div>
                      );
                    })()}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Passenger Information */}
      <div className="rog-card">
        <div className="rog-card-header">
          <h3 className="rog-card-title">
            <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z" />
            </svg>
            乘客資訊
          </h3>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          <div className="form-group">
            <label htmlFor="adultCount" className="form-label">成人票數</label>
            <input
              {...register('adultCount', { 
                min: { value: 0, message: '票數不能為負數' },
                max: { value: 10, message: '票數不能超過10張' }
              })}
              type="number"
              id="adultCount"
              min="0"
              max="10"
              className="rog-input"
            />
            {errors.adultCount && (
              <p className="text-rog-danger text-sm mt-1">{errors.adultCount.message}</p>
            )}
          </div>

          <div className="form-group">
            <label htmlFor="studentCount" className="form-label">學生票數</label>
            <input
              {...register('studentCount', { 
                min: { value: 0, message: '票數不能為負數' },
                max: { value: 10, message: '票數不能超過10張' }
              })}
              type="number"
              id="studentCount"
              min="0"
              max="10"
              className="rog-input"
            />
            {errors.studentCount && (
              <p className="text-rog-danger text-sm mt-1">{errors.studentCount.message}</p>
            )}
          </div>

          <div className="form-group">
            <label htmlFor="childCount" className="form-label">兒童票數</label>
            <input
              {...register('childCount', { 
                min: { value: 0, message: '票數不能為負數' },
                max: { value: 10, message: '票數不能超過10張' }
              })}
              type="number"
              id="childCount"
              min="0"
              max="10"
              className="rog-input"
            />
            {errors.childCount && (
              <p className="text-rog-danger text-sm mt-1">{errors.childCount.message}</p>
            )}
          </div>

          <div className="form-group">
            <label htmlFor="seniorCount" className="form-label">敬老票數</label>
            <input
              {...register('seniorCount', { 
                min: { value: 0, message: '票數不能為負數' },
                max: { value: 10, message: '票數不能超過10張' }
              })}
              type="number"
              id="seniorCount"
              min="0"
              max="10"
              className="rog-input"
            />
            {errors.seniorCount && (
              <p className="text-rog-danger text-sm mt-1">{errors.seniorCount.message}</p>
            )}
          </div>

          <div className="form-group">
            <label htmlFor="disabledCount" className="form-label">愛心票數</label>
            <input
              {...register('disabledCount', { 
                min: { value: 0, message: '票數不能為負數' },
                max: { value: 10, message: '票數不能超過10張' }
              })}
              type="number"
              id="disabledCount"
              min="0"
              max="10"
              className="rog-input"
            />
            {errors.disabledCount && (
              <p className="text-rog-danger text-sm mt-1">{errors.disabledCount.message}</p>
            )}
          </div>
        </div>

        {/* Real-time Ticket Count Display */}
        <div className="mt-4 p-3 bg-bg-input rounded-lg">
          <div className="flex items-center justify-between">
            <span className="text-text-muted text-sm">總票數</span>
            <span className={`font-semibold ${
              (Number(adultCount) || 0) + (Number(studentCount) || 0) + (Number(childCount) || 0) + 
              (Number(seniorCount) || 0) + (Number(disabledCount) || 0) > 10 
                ? 'text-rog-danger' 
                : (Number(adultCount) || 0) + (Number(studentCount) || 0) + (Number(childCount) || 0) + 
                  (Number(seniorCount) || 0) + (Number(disabledCount) || 0) === 0
                  ? 'text-rog-warning'
                  : 'text-rog-success'
            }`}>
              {(Number(adultCount) || 0) + (Number(studentCount) || 0) + (Number(childCount) || 0) + 
               (Number(seniorCount) || 0) + (Number(disabledCount) || 0)} / 10 張
            </span>
          </div>
          {(Number(adultCount) || 0) + (Number(studentCount) || 0) + (Number(childCount) || 0) + 
           (Number(seniorCount) || 0) + (Number(disabledCount) || 0) > 10 && (
            <p className="text-rog-danger text-xs mt-1">票數超過限制</p>
          )}
        </div>

        {/* Ticket Count Validation */}
        {adultCount === 0 && studentCount === 0 && childCount === 0 && seniorCount === 0 && disabledCount === 0 && (
          <p className="text-rog-danger text-sm mt-2">至少需要選擇一張票</p>
        )}
      </div>

      {/* Preferences */}
      <div className="rog-card">
        <div className="rog-card-header">
          <h3 className="rog-card-title">
            <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 6V4m0 2a2 2 0 100 4m0-4a2 2 0 110 4m-6 8a2 2 0 100-4m0 4a2 2 0 100-4m0 4v2m0-6V4m6 6v10m6-2a2 2 0 100-4m0 4a2 2 0 100-4m0 4v2m0-6V4" />
            </svg>
            偏好設定
          </h3>
        </div>

        <div className="form-grid">
          <div className="form-group">
            <label htmlFor="seatPreference" className="form-label">座位偏好</label>
            <select
              {...register('seatPreference')}
              id="seatPreference"
              className="rog-select"
            >
              <option value={0}>不指定</option>
              <option value={1}>靠窗</option>
              <option value={2}>靠走道</option>
            </select>
          </div>

          <div className="form-group">
            <label htmlFor="classType" className="form-label">車廂類型</label>
            <select
              {...register('classType', { valueAsNumber: true })}
              id="classType"
              className="rog-select"
            >
              <option value={0}>標準車廂</option>
              <option value={1}>商務車廂</option>
            </select>
            {isBusinessWithStudent && (
              <p className="text-rog-danger text-xs mt-1">
                大學生優惠票僅適用於標準車廂（無法訂購商務車廂）
              </p>
            )}
          </div>

          <div className="form-group">
            <label htmlFor="trainIndex" className="form-label">車次順序索引（選填，第幾班）</label>
            <input
              {...register('trainIndex', {
                min: { value: 1, message: '車次索引必須大於0' }
              })}
              type="number"
              id="trainIndex"
              min="1"
              className="rog-input"
              placeholder="不指定"
            />
            {errors.trainIndex && (
              <p className="text-rog-danger text-sm mt-1">{errors.trainIndex.message}</p>
            )}
          </div>

          <div className="form-group">
            <label className="form-label">驗證碼設定</label>
            <div className="flex items-center gap-3 pt-1">
              <div className="flex items-center gap-2">
                <div className="w-4 h-4 bg-rog-success rounded flex items-center justify-center">
                  <svg className="w-3 h-3 text-white" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
                  </svg>
                </div>
                <span className="text-text-secondary">OCR AI Recognition Enabled</span>
              </div>
              <input
                {...register('useOCR')}
                type="hidden"
                value="true"
              />
            </div>
          </div>
        </div>
      </div>

      {/* Scheduled Booking Settings */}
      {bookingMode === 'scheduled' && (
        <div className="rog-card border-rog-primary/30 bg-rog-primary/5">
          <div className="rog-card-header">
            <h3 className="rog-card-title">
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
              </svg>
              排程設定
            </h3>
          </div>

          <div className="form-grid">
            <div className="form-group">
              <label htmlFor="intervalMinutes" className="form-label">重試間隔（分鐘）</label>
              <input
                {...register('intervalMinutes', {
                  required: '請設定重試間隔',
                  min: { value: 1, message: '間隔至少1分鐘' },
                  max: { value: 60, message: '間隔不能超過60分鐘' }
                })}
                type="number"
                id="intervalMinutes"
                min="1"
                max="60"
                className="rog-input"
              />
              {errors.intervalMinutes && (
                <p className="text-rog-danger text-sm mt-1">{errors.intervalMinutes.message}</p>
              )}
            </div>

            <div className="form-group">
              <label htmlFor="maxAttempts" className="form-label">最大嘗試次數（選填）</label>
              <input
                {...register('maxAttempts', {
                  min: { value: 1, message: '至少嘗試1次' }
                })}
                type="number"
                id="maxAttempts"
                min="1"
                className="rog-input"
                placeholder="不限制"
              />
              {errors.maxAttempts && (
                <p className="text-rog-danger text-sm mt-1">{errors.maxAttempts.message}</p>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Submit Button */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex-1 min-w-0">
          {timetableAnalysis.studentBlockReason && (
            <p className="text-rog-danger text-sm font-medium">
              已禁止送出：{timetableAnalysis.studentBlockReason}
            </p>
          )}
        </div>
        <button
          type="submit"
          disabled={
            isSubmitting ||
            !thsrInfo?.personal_id ||
            Boolean(timetableAnalysis.studentBlockReason) ||
            (hasStudentTicket && timetableLoading)
          }
          className={`rog-btn rog-btn-primary flex items-center gap-2 min-w-48 ${
            timetableAnalysis.studentBlockReason || (hasStudentTicket && timetableLoading)
              ? 'opacity-50 cursor-not-allowed hover:scale-100'
              : ''
          }`}
        >
          {isSubmitting ? (
            <>
              <LoadingSpinner size="small" />
              建立中...
            </>
          ) : hasStudentTicket && timetableLoading ? (
            <>
              <LoadingSpinner size="small" />
              驗證大學生班次中...
            </>
          ) : (
            <>
              <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 19l9 2-9-18-9 18 9-2zm0 0v-8" />
              </svg>
              建立排程
            </>
          )}
        </button>
      </div>

      {!thsrInfo?.personal_id && (
        <div className="text-center p-4 bg-rog-warning/10 border border-rog-warning/30 rounded-lg">
          <p className="text-rog-warning">
            請先在<a href="/profile" className="underline hover:text-rog-warning-light">個人設定</a>中設定身分證字號
          </p>
        </div>
      )}
    </form>
  );
};

export default BookingForm;
