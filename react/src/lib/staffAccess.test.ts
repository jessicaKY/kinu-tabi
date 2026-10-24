import { describe, it, expect, vi } from 'vitest'
import { staffPermissions, staffDestination, switchStaff } from './staffAccess'

describe('staff access and account switch', () => {
  it('separates member, store staff and administrator permissions', () => {
    expect(staffPermissions([])).toEqual({staff:false,admin:false})
    expect(staffPermissions([{store_id:'tokyo',role:'STAFF'}])).toEqual({staff:true,admin:false})
    expect(staffPermissions([{store_id:'tokyo',role:'ADMIN'}])).toEqual({staff:true,admin:true})
    expect(staffPermissions([{store_id:'',role:'ADMIN'}])).toEqual({staff:false,admin:false})
  })
  it('waits for identity and sends nonstaff home without signing out', () => {
    expect(staffDestination(true,false,false,'/admin/bookings')).toBeNull()
    expect(staffDestination(true,true,false,'/admin/bookings')).toBe('/')
    expect(staffDestination(true,true,true,'/admin/bookings')).toBeNull()
    expect(staffDestination(false,true,false,'/admin/bookings?date=2026-10-25')).toBe('/login?returnTo=%2Fadmin%2Fbookings%3Fdate%3D2026-10-25')
  })
  it('does nothing when confirmation is cancelled', async () => {
    const logout=vi.fn(),navigate=vi.fn()
    await switchStaff(()=>false,logout,navigate,'/admin')
    expect(logout).not.toHaveBeenCalled();expect(navigate).not.toHaveBeenCalled()
  })
  it('waits for actual logout before navigating and preserves the original route', async () => {
    let resolve!:()=>void
    const logout=vi.fn(()=>new Promise<void>(r=>{resolve=r})),navigate=vi.fn()
    const pending=switchStaff(()=>true,logout,navigate,'/admin/bookings/KB123?date=2026-10-25')
    expect(logout).toHaveBeenCalledOnce();expect(navigate).not.toHaveBeenCalled()
    resolve();await pending
    expect(navigate).toHaveBeenCalledWith('/login?returnTo=%2Fadmin%2Fbookings%2FKB123%3Fdate%3D2026-10-25')
  })
  it('does not navigate if logout fails', async () => {
    const navigate=vi.fn()
    await expect(switchStaff(()=>true,()=>Promise.reject(new Error('offline')),navigate,'/admin')).rejects.toThrow('offline')
    expect(navigate).not.toHaveBeenCalled()
  })
})
