# Windows desktop interoperability checklist / Windows 실환경 점검

The automated suites and portable startup checks use isolated data. Native Explorer
GUI/OLE interactions below have **not** been exercised in an interactive Windows
desktop session by this development environment. They remain manual checks, even
when Windows CI, native NTFS tests and executable startup checks pass.

자동 검증과 포터블 시작 검사는 격리된 데이터를 사용합니다. 아래 Explorer GUI/OLE
상호작용은 이 개발 환경의 실제 Windows 데스크톱 세션에서 **미실행**입니다. Windows CI·
NTFS 테스트·EXE 시작 검사가 통과해도 수동 검증을 완료한 것으로 간주하지 않습니다.

Use disposable folders and copies. Keep user files and recovery data out of fixtures.
임시 폴더와 복사본으로 확인하고 실제 사용자 파일·복구 기록은 사용하지 마세요.

| Check / 항목 | Expected / 기대 결과 | Manual status / 수동 상태 |
| --- | --- | --- |
| Explorer → app Ctrl+C/V, multiple Unicode/space names | Copy, conflict review and app Undo / 복사·충돌·Undo | Pending / 미실행 |
| App → Explorer Ctrl+C/V | Standard local-file URLs / 표준 실제 파일 참조 | Pending / 미실행 |
| Both directions Ctrl+X/V | Correct cut effect; only consumed references cleared / 이동·소비 참조만 정리 | Pending / 미실행 |
| Explorer → app drag, Ctrl/Shift, blank/nested target | Requested copy/move, exact destination, no duplicate deletion / 대상·수정 키·이중 삭제 방지 | Pending / 미실행 |
| App → Explorer native drag | Real files only; external shell operations belong to Explorer / 실제 파일만·외부 작업은 Explorer 담당 | Pending / 미실행 |
| Dual-pane drag and opposite-pane actions | Independent roots, conflict checks and app Undo / 독립 경로·충돌·Undo | Pending / 미실행 |
| Move-only source or Ctrl+Shift link request | Reject unsupported contract; suggest Cut/Paste / 미지원 계약 거절 | Pending / 미실행 |
| Read-only mode, incoming/outgoing drag and paste | Incoming writes/cut blocked, outgoing move not advertised / 쓰기·잘라내기 차단·외부 이동 미제공 | Pending / 미실행 |
| Virtual parents, deleted comparison paths and ZIP members | No ordinary real-file mutation/drop/export / 실제 파일 작업 대상에서 제외 | Pending / 미실행 |
| `.lnk`, default application and Open With | OS activation, literal filename argument, useful failure message / OS 실행·인수·오류 안내 | Pending / 미실행 |
| Cross-drive transfer, disconnected share/removable device | No unexpected overwrite or source loss; actionable error / 덮어쓰기·원본 손실 방지 | Pending / 미실행 |
| Locked/read-only files and denied ACL | Preserve source/partial target; explain OS restriction / 원본·부분 출력 보존·OS 오류 안내 | Pending / 미실행 |
| NTFS junction and >260-character path on deployment machine | Reject unsafe junction traversal; respect actual long-path policy / 링크 순회 차단·실제 긴 경로 정책 확인 | Pending / 미실행 |
| Recycle bin, app close during work, relocated portable settings/history | Existing deletion policy and safe shutdown; data retained / 기존 삭제·종료 정책·설정/기록 유지 | Pending / 미실행 |

Automated coverage includes MIME/effect validation, quoted paths, source-change
checks, engine-owned drop acknowledgement, destination selection, retry/Undo,
read-only entrypoints, Windows junction/long-path capability checks and native
EXE/ZIP startup/relocation. Optional OS capabilities can be skipped with an explicit
reason; native desktop interaction is not inferred from those tests.

자동 검증은 MIME·DropEffect·따옴표 경로·원본 변경·드롭 응답·대상 선택·재시도/Undo·
읽기 전용·Windows Junction/긴 경로 지원 여부·EXE/ZIP 시작과 이동을 다룹니다. OS가
기능을 제공하지 않으면 사유를 남겨 건너뛸 수 있으며 실제 데스크톱 상호작용을 추정하지 않습니다.
