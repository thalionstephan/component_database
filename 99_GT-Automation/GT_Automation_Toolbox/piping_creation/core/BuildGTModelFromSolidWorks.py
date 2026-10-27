import subprocess as sb
import win32com.client          #needs to be installed first, not native to python
import pythoncom
import time
import numpy as np              #may need to be installed first, not native to python    
import sys
import pandas as pd             #may need to be installed first, not native to python  
import os
import tkinter as tk
import functools
import subprocess
import re
import yaml
from datetime import datetime
import openpyxl

def startSW():
    ## Starts Solidworks
    SW_PROCESS_NAME = r'"C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\SLDWORKS.exe"'
    sb.Popen(SW_PROCESS_NAME)

def shutSW():
    ## Kills Solidworks
    sb.call('Taskkill /IM SLDWORKS.exe /F')

MK_E_UNAVAILABLE = -2147221021   # ROT lookup found no running server

def _attachToRunningSW():
    ## Returns the running SolidWorks instance, or None when there is none.
    ## Any other COM failure (e.g. CO_E_NOTINITIALIZED) is a real error.
    try:
        return win32com.client.GetActiveObject("SLDWORKS.Application")
    except pythoncom.com_error as e:
        if e.args and e.args[0] == MK_E_UNAVAILABLE:
            return None
        raise

def connectToSW(exe=None, timeout=120, poll=1.0):
    ## Attaches to a running SolidWorks; otherwise launches `exe` and waits for it.
    ## Without `exe` it falls back to the COM-registered SolidWorks.
    sw = _attachToRunningSW()
    if sw is not None:
        return sw

    if not exe:
        return win32com.client.Dispatch("SLDWORKS.Application")

    sb.Popen([exe])
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(poll)
        sw = _attachToRunningSW()
        if sw is not None:
            return sw
    raise RuntimeError(f"SolidWorks did not start within {timeout} s: {exe}")

def openFile(sw, Path):
    ## With connection established (sw), opens part, assembly, or drawing file            
    f = sw.getopendocspec(Path)
    model = sw.opendoc7(f)
    return model

def updatePrt(model):
    ## Rebuilds the active part, assembly, or drawing (model)
    model.EditRebuild3

#tkinter function to highlight objects in Solidworks when their checkboxes are selected in the dialogue box 
def checkBoxSelected(component, is_selected, index):
    if is_selected[index]:
        component.DeSelect
        is_selected[index] = False
    else:
        component.Select4(True, swSelData, False)
        is_selected[index] = True


#function to delete all components from the flow branches that have been selected by the user
def confirmSelection(checkbox_states, checked_pdms, checked_components, refined_flowbranches_PDMs, refined_flowbranches_components):

    #removing the component number after the PDM so that the same components also have identical pdms
    to_be_deleted_pdms = [pdm.split("-")[0] for pdm in checked_pdms if checkbox_states[checked_pdms.index(pdm)].get()]


    #iterating through the refined flowbranches and deleting any component and pdm that has been specified by user input
    for pdm_reference in to_be_deleted_pdms:
        for sublist in refined_flowbranches_PDMs:
            if type(sublist) is list:
                for pdm in sublist:
                    if pdm_reference == pdm.split("-")[0]:
                        
                        #first and last components in a branch cannot be deleted to preserve the structure of the branches
                        if 0 < sublist.index(pdm) < len(sublist)-1:
                            del refined_flowbranches_components[refined_flowbranches_PDMs.index(sublist)][sublist.index(pdm)]
                            del refined_flowbranches_PDMs[refined_flowbranches_PDMs.index(sublist)][sublist.index(pdm)]
            else:
                if pdm_reference==sublist.split("-")[0]:
                    
                    #first and last components in a branch cannot be deleted to preserve the structure of the branches
                    if 0 < refined_flowbranches_PDMs.index(sublist) < len(refined_flowbranches_PDMs)-1:
                        del refined_flowbranches_components[refined_flowbranches_PDMs.index(sublist)]
                        del refined_flowbranches_PDMs[refined_flowbranches_PDMs.index(sublist)]
    # window.destroy()

    
def checkPDM(component):
    """given a component, checks if name of the component is a pdm number of a flow-relevant one (piping, flowsplits, valves etc)
    
        also checks for some keywords in the pathnames to leave out more specific, non relevant parts

    Args:
        component (SolidWorks component Object): component whose PDM-number should be checked

    Returns:
        Boolean: True if the component is relevant to the flow path, False if not
    """
    if component.IsSuppressed:
        return False
    banned_part_labels = ["LOOSE PLATE", "Clamps"] # list of ignored part labels
    for label in banned_part_labels:
        if label.casefold() in component.GetPathName.casefold():
            return False
        
    match = re.search(r"\d{3}\D\d{3}\D\d{4}", component.Name2.split("/")[-1])
    PDM_number = ""
    if match:
        PDM_number = match.group(0)
    identifier = ""
    if len(PDM_number.split("."))>1:
        identifier = PDM_number.split(".")[0] + "." + PDM_number.split(".")[1]
        if PDM_number.split(".")[1] == "000":
            if len(component.GetChildren)>0:
                return False
        
    valid_PDM_starts = ["003", "007", "011", "012", "006", "009"]
    
    invalid_identities = ["006.000", "009.006", "003.005"]
    
    
    
    

    if PDM_number.split(".")[0] in valid_PDM_starts and identifier not in invalid_identities:
        return True
        
    return False

def boundingBoxOverlap(component1, component2, tolerance):
    """checks if the bounding boxes of two given components overlap within a certain tolerance

    Args:
        component1, component2 (SolidWorks component Object): components to be checked for overlap
        tolerance (float): tolerance for overlap in m

    Returns:
        Boolean: True if the bounding boxes overlap within the specified tolerance, False if not
    """
    
    bounding_box1 = list(component1.GetBox(False, False))
    bounding_box2 = list(component2.GetBox(False, False))
    
    # the API gives index 0-3 as the lower and 3-6 as the upper bounds
    for index in range(0, 3):
        bounding_box1[index] = bounding_box1[index] - tolerance
        bounding_box2[index] = bounding_box2[index] - tolerance
        
    for index in range(3, 6):
        bounding_box1[index] = bounding_box1[index] + tolerance
        bounding_box2[index] = bounding_box2[index] + tolerance
    #boxes overlap if all 3 dimensions overlap
    x_overlap = bounding_box1[0] < bounding_box2[3] and bounding_box1[3] > bounding_box2[0]
    y_overlap = bounding_box1[1] < bounding_box2[4] and bounding_box1[4] > bounding_box2[1]
    z_overlap = bounding_box1[2] < bounding_box2[5] and bounding_box1[5] > bounding_box2[2]
    
    return x_overlap and y_overlap and z_overlap

def computeElevationChange(component1, component2):
    bounding_box1 = list(component1.GetBox(False, False))
    bounding_box2 = list(component2.GetBox(False, False))

    if abs((bounding_box1[5]-bounding_box2[5])-(bounding_box2[2]-bounding_box1[2])) < 0.001:
        return 0
    else:
        return bounding_box2[5]-bounding_box1[5]


def branchBuildingLoop(components, PDMs, ordered_components, ordered_PDMs, ordered_elevations, inlets, inlet_PDMs, outlets, base_tolerance, tolerance_increment, max_tolerance, swMeasure):
    """function building the list of ordered components and PDMs in different branches.
        works on the arrays in place, so ordered_components and ordered_PDMs will be modified
    
        has two modes specified by the manual_control_flag: for a value of 1, the user has to manually specify the correct continuation of the flow path in case of ambiguity, with a 0 the algorithm automatically tries to find the correct continuation
        
        

    Args:
        components (SolidWorks component Array): unordered list of all components in current assembly
        PDMs (String Array): unordered list of all PDm numbers in assembly, has the same order as components
        ordered_components (2D SolidWorks component Array): components in Assembly ordered flow direction and separated by branches
        ordered_PDMs (2D String Array): PDMs corresponding to ordered_components
        inlets (SolidWorks component Array): list of inlet components as selected by user
        inlet_PDMs (String Array): PDMs corresponding to inlets
        outlets (SolidWorks component Array): list of outlet components as selected by user
        base_tolerance (float): starting value for tolerance regarding bounding box overlap in m
        tolerance_increment (float): tolerance increment in m
        max_tolerance (float): maximum tolerance in m
        swMeasure (SolidWorks Measure interface) : SolidWorks Measure Interface Object (usage and methods can be looked up in the SolidWorks API Help)
    """
    # control parameters for the algorithm loop
    inlets_copy = inlets[:]
    inlet_PDMs_copy = inlet_PDMs[:]
    index_list = []                             #list for storing potential neighbour indices
    base_tolerance = base_tolerance             #base tolerance for bounding box match in meteres
    tolerance_increment = tolerance_increment   #tolerance increments for when no match is found in meteres
    max_tolerance = max_tolerance               #maximum tolerance allowed before loop is aborted in metres
    tolerance = base_tolerance                  #starting tolerance for algorithm
    current_branch = 0                          #index of flow branch currently worked on
    nr_of_branches = 1                          #nr of total found branches in the model at any given point
    elevation_list = []

    
    #main Loop
    while current_branch < nr_of_branches and len(components) !=0:
        
        tolerance = base_tolerance
        
        #building of current branch
        while len(components) != 0 and tolerance <= max_tolerance:
            index_list = []
            elevation_list = []
            
            #Iterating over all unused components and comparing them to the last component in the current branch
            #   -first the bounding boxes are compared as a preliminary condition, as this is a lot faster than the distance measurement
            #   -then we measure if the two components intersect or are sufficiently close (1-5mm, depending on current state of tolerance)
            #   -if both conditions are met, the components are consdered to be connected
            for index, component2 in enumerate(components):
                component1 = ordered_components[current_branch][-1]
                
                if component1 in outlets:
                    tolerance = max_tolerance * 2
                    break
                elif component1 in inlets_copy:
                    tolerance = max_tolerance * 2
                    del inlet_PDMs_copy[inlets_copy.index(component1)]
                    del inlets_copy[inlets_copy.index(component1)]
                    break
                elif component1 in sensors:
                    break
                
                
                
                if boundingBoxOverlap(component1, component2, tolerance):
                    component1.Select4(False, swSelData, False)
                    component2.Select4(True, swSelData, False)
                    swMeasure.Calculate
                    if swMeasure.IsIntersect or abs(swMeasure.Distance) < tolerance/2:
                        elevation_list.append(computeElevationChange(component1, component2))
                        index_list.append(index)

            #check for the number of connected components found: 
            #   - if none are found, the tolerance is increased and the loop restarts
            #   - if one is found, it is appended to the current branch and the next iteration starts
            #   - if multiple are found, a new branch is created for each with the current component as the starting component  of the new branch
            match len(index_list):
                case 0:
                    tolerance += tolerance_increment
                
                case 1:
                    ordered_components[current_branch].append(components[index_list[0]])
                    ordered_PDMs[current_branch].append(PDMs[index_list[0]])
                    ordered_components[current_branch][-1].SetVisibility(1, 1)
                    ordered_elevations[current_branch].append(elevation_list[0])
                    del components[index_list[0]]
                    del PDMs[index_list[0]]
                    tolerance = base_tolerance
                case _:
                    for current_index in reversed(index_list):
                        ordered_components.append([ordered_components[current_branch][-1], components[current_index]])
                        ordered_PDMs.append([ordered_PDMs[current_branch][-1], PDMs[current_index]])
                        ordered_elevations.append([ordered_elevations[current_branch][-1], elevation_list[index_list.index(current_index)]])
                        components[current_index].SetVisibility(1, 1)
                        del components[current_index]
                        del PDMs[current_index]
                    nr_of_branches = nr_of_branches + len(index_list)
                    tolerance = base_tolerance
                    break

        
        current_branch = current_branch + 1
        #if the last started branch has been completed, check if there are unused inlets and start a new branch with the first unused inlet
        
        if current_branch == nr_of_branches and len(inlet_PDMs_copy) > 0:
            ordered_components.append([inlets_copy[0]])
            ordered_PDMs.append([inlet_PDMs_copy[0]])
            ordered_elevations.append([0])
            inlets_copy[0].SetVisibility(1, 1)
            del PDMs[components.index(inlets_copy[0])]
            del components[components.index(inlets_copy[0])]
            del inlets_copy[0]
            del inlet_PDMs_copy[0]
            nr_of_branches = nr_of_branches + 1

        
    inlets.insert(0, ordered_components[0][0])
    inlet_PDMs.insert(0, ordered_PDMs[0][0])

def createExcelFromComponentList(final_components, final_PDMs, merge_components, final_elevations, flow_splits, inlets, outlets, sensors, attached_components):
    """takes correctly formatted component and PDM lists as well as the locations of inlets/splits/merges as input and generates an excel List for further automation of GT-models
    
    excel-data gets generated as a dictionary which is then exported to Excel via a pandas Dataframe

    Args:
        final_components (2D SolidWorks component Array): component lists in order as generated by refineFlowBranches
        final_PDMs (2D String Array): PDM lists in same format as final_coomponents
        merge_components (SolidWorks component Array): components where a flow-path merge is located
        flow_splits (SolidWorks component Array): components where the flow path splits 
        inlets (SolidWorks component Array): inlet components as selected by the user
        outlets (SolidWorks component Array): outlet components as selected by the user
        sensors (SolidWorks component Array): sensor components as returned from refineFlowBranches()
        attached_components (SolidWorks component Array) : components, where the sensors are attached in the flow path, in the same order as sensors[]

    """
    
    
    column_names_in_order = ["component", "type", "info_1", "info_2", "sensor_1", "sensor_2", "sensor_3", "elevation"]
    sheet_dataFrames = []
    
    #dictionaries for flow splits and merges which have been used as well as an index for both used to name them sequentially
    #inlets only need an index as wevery inlet can only be used once anyway
    split_dict = {}
    split_counter = 1
    merge_dict = {}
    merge_counter = 1
    inlet_counter = 1
    outlet_counter = 1

    for index, component_list in enumerate(final_components):
        column_dict = {}
        
        for column in column_names_in_order:
            column_dict[column] = []
        
        #if first component in current branch is an inlet, setup a first row indicating it
        if component_list[0] in inlets:
            component_list[0].Select4(False, swSelData, False)
            column_dict["component"].append("Inlet-" + str(inlet_counter))
            user_input = input("Please provide an Inlet description for the inlet at Component: " + component_list[0].Name2.split("/")[-1] + "\n")
            column_dict["type"].append(user_input) 
            column_dict["info_1"].append("")
            column_dict["info_2"].append("")
            column_dict["sensor_1"].append("")
            column_dict["sensor_2"].append("")
            column_dict["sensor_3"].append("")
            column_dict["elevation"].append("")
            inlet_counter += 1
            # del inlets[inlets.index(component_list[0])]
            
        #if first component in current branch is a flow split, setup a first row indicating it
        elif component_list[0] in flow_splits:
            column_dict["component"].append("t_split_" + split_dict[final_components[index][0].Name2])
            column_dict["type"].append("")
            column_dict["info_1"].append("")
            column_dict["info_2"].append("")
            column_dict["sensor_1"].append("")
            column_dict["sensor_2"].append("")
            column_dict["sensor_3"].append("")
            column_dict["elevation"].append(final_elevations[index][0])
            # del final_PDMs[index][0]
            # del final_elevations[index][0]
            # del component_list[0]
            
            
        #iterate over components in current branch and generate rows in the excel corresponding to the component type/PDM-number
        for component in component_list:
            column_dict["component"].append(final_PDMs[index][component_list.index(component)].split("-")[0])
            column_dict["elevation"].append(final_elevations[index][component_list.index(component)])
            
            #handling of flow splits: 
            if component in flow_splits:
                column_dict["type"].append("t_piece")
                column_dict["info_1"].append("t_split_" + str(split_counter))
                split_dict[final_components[index][component_list.index(component)].Name2] = str(split_counter)
                split_counter += 1
                
            elif component in merge_components:
                #if the found merge component has already been used once, the last row has to be modified accordingly and the branch is done
                if final_components[index][component_list.index(component)].Name2 in merge_dict:
                    del column_dict["component"][-1]
                    del column_dict["elevation"][-1]
                    column_dict["info_1"][-1] = "t_merge_" + merge_dict[final_components[index][component_list.index(component)].Name2]
                    break
                #if it has not already been used, proceed as normal and add it to the dictionary of already used components along with its index
                else:
                    column_dict["type"].append("t_piece")
                    column_dict["info_1"].append("t_merge_" + str(merge_counter))
                    merge_dict[final_components[index][component_list.index(component)].Name2] = str(merge_counter)
                    merge_counter +=1
                    
            #main component handling:
            #   -divide components by PDM-number as first filter
            #   -For pipes, check if they are straight and add Diameter/Length to the excel for automatic modeling
            #   -for standart parts, check if it is a mechanical valve, as they need an extra identifier, else just mark it as std
            #naming conventions can be looked up on slide 8 of https://fstanywhere.sharepoint.com/:p:/r/sites/org-t-LCFCS-Development-0023SystemSimulation_EAk/Shared%20Documents/0023%20System%20Simulation_EAk/04%201D%20System%20Simulation/00_Organization/01_General/00_General_Information/Presentation/01_Automation/250521_SolidWork-PDM-Automation%20.pptx?d=wd15a779e44e54686b96f27306e21c690&csf=1&web=1&e=Hv8ogQ
            else:
                match final_PDMs[index][component_list.index(component)].split(".")[0]:
                    
                    case "003":
                        if final_PDMs[index][component_list.index(component)].split(".")[1] in ["020", "037"]:
                            column_dict["type"].append("from_component")
                            column_dict["info_1"].append(component.ComponentReference)
                        else:
                            column_dict["type"].append("std")
                            column_dict["info_1"].append("")
                            
                    case "007":
                        column_dict["type"].append("from_component")
                        column_dict["info_1"].append(component.ComponentReference)
                    
                    case "009":
                        del column_dict["component"][-1]
                        column_dict["sensor_1"][-1] = component.ComponentReference
                        continue
                    
                    case "011":
                        if checkForStraightPipe(component):
                            pipe_length, pipe_diameter = getPipeDimensions(component)
                            pipe_length = round(pipe_length, 2)
                            pipe_diameter = round(pipe_diameter, 2)
                            column_dict["type"].append("D=" + str(pipe_diameter) + " L=" + str(pipe_length))
                            column_dict["info_1"].append("")
                        else:
                            column_dict["type"].append("from_local")
                            column_dict["info_1"].append("")
                            
                    case "012":
                        column_dict["type"].append("from_local")
                        column_dict["info_1"].append("")
                        
                    case "006":
                        column_dict["type"].append("from_component")
                        column_dict["info_1"].append(component.ComponentReference)
                        
                    case "000":
                        column_dict["type"].append("from_component")
                        column_dict["info_1"].append(component.ComponentReference)
                        
                    case _:
                        column_dict["type"].append("PDM not recognized!")
                        column_dict["info_1"].append("PDM not recognized!")
                                             
            column_dict["info_2"].append("")
            #Sensor check: As there may be multpile sensors attached to the same Pipe, we check 3 times for sensors
            for counter in range(1, 4):
                if component in attached_components:
                    column_dict["sensor_"+ str(counter)].append(sensors[attached_components.index(component)].ComponentReference)
                    counter +=1
                    # del sensors[attached_components.index(component)]
                    # del attached_components[attached_components.index(component)]
                else:
                    column_dict["sensor_"+ str(counter)].append("")
            
                
            
        #check if last entry in column_dict is an outlet and prompt for user input when it is
        if component_list[-1] in outlets and "tk".casefold() not in column_dict["info_1"][-1].casefold():
            component_list[-1].Select4(False, swSelData, False)
            user_input = input("Please provide an outlet description for the outlet at Component: " +  component_list[-1].Name2 + "\n" + "If there should be a cap at the end write cap\n")
            if user_input.casefold() == "cap".casefold():
                column_dict["component"].append("cap")
                column_dict["type"].append("")
            else:
                column_dict["component"].append("Outlet-" + str(outlet_counter))
                column_dict["type"].append(user_input)
                outlet_counter += 1
                
            column_dict["info_1"].append("")
            column_dict["info_2"].append("")
            column_dict["sensor_1"].append("")
            column_dict["sensor_2"].append("")
            column_dict["sensor_3"].append("")
            column_dict["elevation"].append(0)
            
            
        #if the last component is not an outlet, flow merge or tank, automatically add a cap to it
        if "outlet".casefold() not in column_dict["component"][-1].casefold() and "cap" not in column_dict["component"][-1].casefold() and "tk".casefold() not in column_dict["info_1"][-1].casefold() and "inlet".casefold() not in column_dict["info_1"][-1].casefold():
            column_dict["component"].append("cap")
            column_dict["type"].append("")
            column_dict["info_1"].append("")
            column_dict["info_2"].append("")
            column_dict["sensor_1"].append("")
            column_dict["sensor_2"].append("")
            column_dict["sensor_3"].append("")
            column_dict["elevation"].append(0)
        
        
        sheet_dataFrames.append(pd.DataFrame(column_dict))
        print(sheet_dataFrames[-1])
        
    try:
        with pd.ExcelWriter("D:\\Toolbox\\02_Python\\03_Solidworks_Automation\\01_Piping\\flowBranches.xlsx") as writer:
            for i in range(0, len(sheet_dataFrames)):
                sheet_name = "Sheet" + str(i+1)
                sheet_dataFrames[i].to_excel(writer, sheet_name=sheet_name, index=False)
        
    except:
        print("excel sheet must be closed before the new Media Path can be saved")
        user_input = input("If the file has been closed and you want to retry, input 1, otherwise just press enter\n")
        if user_input == "1":
            with pd.ExcelWriter("testResults.xlsx") as writer:
                for i in range(0, len(sheet_dataFrames)):
                    sheet_name = "Sheet" + str(i+1)
                    sheet_dataFrames[i].to_excel(writer, sheet_name=sheet_name, index=False)

        
def createYAMLFromComponentList(final_components, final_PDMs, merge_components, final_elevations, flow_splits, inlets, outlets, sensors, attached_components):
    
    #dictionaries for flow splits and merges which have been used as well as an index for both used to name them sequentially
    #inlets only need an index as wevery inlet can only be used once anyway
    split_counter = 1
    merge_counter = 1
    inlet_counter = 1
    outlet_counter = 1
    sens_counter = 1
    yaml_dict = []
    comp_list = []
    id_no = 0
    # Track used merges and splits (helpful for cross-referencing)
    split_dict = {'comp':[], 'ref':[]}
    merge_dict = {'comp':[], 'ref':[]}
    yaml_dict = []
    temp_dict = {'ref':[]}

    for index, component_list in enumerate(final_components):
        
        #iterate over components in current branch and generate rows in the excel corresponding to the component type/PDM-number
        for comp_no, component in enumerate(component_list):
            print(component.Name2)
            column_dict = {}
            column_dict['id'] = id_no
            elevation_val = final_elevations[index][component_list.index(component)]
            id_no += 1
            
            if component in comp_list:
                if component in split_dict['comp']:
                    ind = split_dict['comp'].index(component)
                    ref_text = split_dict['ref'][ind]
                    temp_dict['ref'] = ref_text
                    # del split_dict['comp'][ind]
                    # del split_dict['ref'][ind]
                    print(f"ref - {ref_text}")
                    
                elif component in merge_dict['comp']:
                    ind = merge_dict['comp'].index(component)
                    ref_text = merge_dict['ref'][ind]
                    yaml_dict[-1]['connect_to'] = ref_text
                    # del merge_dict['comp'][ind]
                    # del merge_dict['ref'][ind]
                    print(f"ref - {ref_text}")
                    
                #yaml_dict.append(column_dict)
              
            if component in inlets:
                print('Inlet-',component.Name2)
                component.Select4(False, swSelData, False)
                user_input = input("Please provide an Inlet_port description: " + component_list[0].Name2.split("/")[-1] + "\n")
                column_dict['port'] = f"Inlet_{inlet_counter}"
                column_dict['port_descr'] = user_input
                inlet_counter += 1
                
            elif component in outlets:
                print('Outlet-',component.Name2)
                component.Select4(False, swSelData, False)
                user_input = input("Please provide an Outlet_port description: " + component_list[0].Name2.split("/")[-1] + "\n")
                if 'cap' in user_input.lower():
                    column_dict['port'] = 'cap'
                else:
                    column_dict['port'] = f"Outlet_{outlet_counter}"
                    column_dict['port_descr'] = user_input
                outlet_counter += 1
                
            if component not in comp_list:
                
                # Split the component name by '/'
                parts = component.Name2.split('/')
                
                # Extract the PDM number from the last or only part
                target_part = parts[-1] if len(parts) > 1 else parts[0]
                pdm_no = target_part.split('-')[0]
                column_dict['pdm'] = pdm_no
                    
                if component in flow_splits:
                    print(f"split {component.Name2}")
                    column_dict['type'] = 't_split'
                    column_dict['ref'] = f"t_split_{split_counter}"
                    if elevation_val != 0:
                        column_dict['elevation'] = elevation_val*1000
                    split_dict['comp'].append(component)
                    split_dict['ref'].append(f"t_split_{split_counter}")
                    split_counter += 1
                    
                elif component in merge_components:
                    
                    print(f"merge {component.Name2}")
                    column_dict['type'] = 't_merge'
                    column_dict['ref'] = f"t_merge_{merge_counter}"
                    if elevation_val != 0:
                        column_dict['elevation'] = elevation_val*1000
                    merge_dict['comp'].append(component)
                    merge_dict['ref'].append(f"t_merge_{merge_counter}")
                    merge_counter += 1
                    
                else:
                    
                    match pdm_no.split(".")[0]:
                        
                        case "003":
                            if component.Name2.split(".")[1] in ["020", "037"]:
                                column_dict["type"] = "from_component"
                                column_dict["pnid_name"] = component.ComponentReference
                                column_dict["file_path"] = ""
                            else:
                                column_dict["type"] = "std"
                                
                        case "007":
                            column_dict["type"] = "from_component"
                            column_dict["pnid_name"] = component.ComponentReference
                        
                        case "009":
                            column_dict["sensor_1"] = component.ComponentReference
                            continue
                        
                        case "011":
                            if checkForStraightPipe(component):
                                pipe_length, pipe_diameter = getPipeDimensions(component)
                                pipe_length = round(pipe_length, 2)
                                pipe_diameter = round(pipe_diameter, 2)
                                column_dict["type"] = "straight_pipe"
                                column_dict["dimension"] = "D=" + str(pipe_diameter) + " L=" + str(pipe_length)
                            else:
                                column_dict["type"] = "from_local"
                                column_dict["file_path"] = ""
                                
                        case "012":
                            column_dict["type"] = "from_local"
                            column_dict["file_path"] = ""
                            
                        case "006":
                            column_dict["type"] = "from_component"
                            column_dict["pnid_name"] = component.ComponentReference
                            
                        case "000":
                            column_dict["type"] = "from_component"
                            column_dict["pnid_name"] = component.ComponentReference
                            
                        case _:
                            column_dict["type"] = "PDM not recognized!"
                            column_dict["info_1"] = "PDM not recognized!"
                    
                if elevation_val != 0:
                    column_dict['elevation'] = f"{elevation_val * 1000:.2f}"
                    # print(f"{elevation_val * 1000:.2f}")
                         
                
                if component in attached_components:
                    atch_index = [i for i,i_comp in enumerate(attached_components) if i_comp == component]
                    if len(atch_index)>1:
                        sens_counter = 1
                        for x in range(len(atch_index)):
                            sensor_ref = sensors[atch_index[x]].ComponentReference
                            column_dict[f"sensor_{sens_counter}"] = sensor_ref
                            sens_counter += 1
                    else:
                        sensor_ref = sensors[atch_index[0]].ComponentReference
                        column_dict["sensor_1"] = sensor_ref
                # print(component.Name2)
                if temp_dict.get('ref'):
                    # there is only coumn_dict['id'] then hold temp_dict
                    
                    if not any([
                            column_dict.get('ref'),
                            column_dict.get('pdm'),
                            column_dict.get('port'),
                            column_dict.get('type'),
                            column_dict.get('elevation')]):
                        print("Component is mostly empty — holding temp_dict")

                    else:
                        column_dict['connect_from'] = temp_dict['ref']
                        temp_dict = {'ref':[]}
                        
                column_dict['cad_ass_no'] = component.Name2                    
            comp_list.append(component)
            yaml_dict.append(column_dict)
        print('----')
        
    timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    file_name = f"flowBranches_{timestamp}.yaml"
    base_dir = r"D:\Toolbox\02_Python\03_Solidworks_Automation\01_Piping"
    yaml_file_path = os.path.join(base_dir, file_name)
    with open(yaml_file_path, 'w') as f:
        yaml.dump(yaml_dict, f, default_flow_style=False, indent=2, sort_keys=False)
    return yaml_dict
        
 
def refineFlowBranches(ordered_components, ordered_PDMs, ordered_elevations, inlets, inlet_PDMs, outlets, sensors):
    """takes the component and PDM lists ordered by branches and combines them to better fit the excel representation later used in further automation

    Args:
        ordered_components (2D SolidWorks component Array): lists for components of different branches in order
        ordered_PDMs (2D String Array): list of PDM numbers of different branches in order
        inlets (SolidWorks Component Array): list of inlet components as selected by user
        inlet_PDMs (String Array): list of inlet PDM numbers in identical order as inlets
        outlets (SolidWorks Component Array): list of outlet components as selected by user
        sensors (SolidWorks Component Array): list of sensor components as selected by user

    Returns:
        combined_branches_components (2D SolidWorks component Array): newly combined lists of ordered components of different branches
        combined_branches_PDMs (2D String Array): newly combined lists of ordered PDM numbers of different branches
        flow_splits (SolidWorks component Array): list of all components where the flow splits 
        sensors_components (SolidWorks component Array): components with sensors attached to them
        sensors_attached (SolidWorks component Array): sensors corresponding to sensors_components
        merge_components (SolidWorks component Array): list of components, where flow is merged 
    """
    PDMs_to_filter = [ "003.005","003.033", ""] #,"003.002" ,"003.001"
    combined_branches_PDMs = []
    combined_branches_components = []
    combined_branches_elevations = []
    flow_splits = []
    flow_split_types = []
    sensors_components = []
    sensors_attached = []
    merge_components = []
    banned_part_labels = ["hose nipple", "sealings"] # list of ignored part labels
    
    
    for index1, component_list in enumerate(ordered_components):      
        index_list = []
        for index2, component in enumerate(component_list):
            PDM_number = ordered_PDMs[index1][index2]
            identifier = ""
            if len(PDM_number.split(".")) > 1:
                identifier = PDM_number.split(".")[0] + "." + PDM_number.split(".")[1]

            if identifier in PDMs_to_filter:
                index_list.append(index2)
            else:
                for label in banned_part_labels:
                    if label.casefold() in component.GetPathName.casefold():
                        index_list.append(index2)
        
        for index in reversed(index_list):
            if ordered_components[index1][index] not in outlets:
                del ordered_components[index1][index]
                del ordered_elevations[index1][index]
                del ordered_PDMs[index1][index]
            
        if component_list[-1] in sensors:
            sensors_components.append(component_list[0])
            sensors_attached.append(component_list[-1])
            del ordered_components[index1]
            del ordered_elevations[index1]
            del ordered_PDMs[index1]
        
    

            
            
    #first make a new branch for every inlet selected by the user
    #if the inlet is found at the end of a flow branch, reverse it and add the last component to the merge components
    for index in range(0, len(inlets)):
        for branch in ordered_components:
            if branch[0] == inlets[index]:
                combined_branches_PDMs.append(ordered_PDMs[ordered_components.index(branch)])
                combined_branches_elevations.append(ordered_elevations[ordered_components.index(branch)])
                combined_branches_components.append(branch)
                del ordered_PDMs[ordered_components.index(branch)]
                del ordered_elevations[ordered_components.index(branch)]
                del ordered_components[ordered_components.index(branch)]
                
            elif branch[-1] == inlets[index]:
                merge_components.append(ordered_components[ordered_components.index(branch)][0])
                combined_branches_PDMs.append(list(reversed(ordered_PDMs[ordered_components.index(branch)])))
                combined_branches_elevations.append(list(reversed(ordered_elevations[ordered_components.index(branch)])))
                combined_branches_components.append(list(reversed(branch)))
                del ordered_PDMs[ordered_components.index(branch)]
                del ordered_elevations[ordered_components.index(branch)]
                del ordered_components[ordered_components.index(branch)]
    
    counter = 0
        
    #any branch that is shorter than 3 components gets checked for validity
    #if it is not ending in an outlet or a sensor and also doesn't have a valid continuation, it gets discarded
    for branch in ordered_components:
        if len(branch) < 3:
            branch[0].Select4(False, swSelData, False)
            for component in branch[1:]:
                component.Select4(True, swSelData, False)
            continuation_found = False
            for comparison_branch in ordered_components:
                if branch[-1] == comparison_branch[0] or branch[-1] in outlets or branch[-1] in sensors_attached:
                    continuation_found = True
            if not continuation_found:
                del ordered_PDMs[ordered_components.index(branch)]
                del ordered_elevations[ordered_components.index(branch)]
                del ordered_components[ordered_components.index(branch)]
                
    
    while len(ordered_PDMs) != 0 and counter <500:
        #for every unfinished branch, try to append other branches until there are no valid continuations left
        for index in range(len(combined_branches_components)):
            branch_appended = True
            while branch_appended == True:
                branch_appended = False
                for subIndex in range(0, len(ordered_components)):
                    if combined_branches_components[index][-1] == ordered_components[subIndex][0]:
                        combined_branches_PDMs[index].pop(-1)
                        combined_branches_elevations[index].pop(-1)
                        combined_branches_components[index].pop(-1)
                        combined_branches_PDMs[index].extend(ordered_PDMs[subIndex])
                        combined_branches_elevations[index].extend(ordered_elevations[subIndex])
                        combined_branches_components[index].extend(ordered_components[subIndex])
                        
                        del ordered_PDMs[subIndex]
                        del ordered_components[subIndex]
                        del ordered_elevations[subIndex]
                        branch_appended = True
                        break
        
        #for all current branches, iterate over components to see if another branch starts
        #start new branch if a match is found and add the current component to the list of flow splits
        for index in range(len(combined_branches_components)):
            for component in combined_branches_components[index][0:len(combined_branches_components[index])-1]:
                for subIndex in range(len(ordered_components)):
                    if component == ordered_components[subIndex][0]:
                        combined_branches_PDMs.append(ordered_PDMs[subIndex])
                        combined_branches_elevations.append(ordered_elevations[subIndex])
                        combined_branches_components.append(ordered_components[subIndex])
                        if component in flow_splits:
                            flow_split_types[flow_splits.index(component)] = "X"
                        else:
                            flow_splits.append(combined_branches_components[index][combined_branches_components[index].index(component)])
                            flow_split_types.append("T")
                        del ordered_components[subIndex]
                        del ordered_elevations[subIndex]
                        del ordered_PDMs[subIndex]
                        break
        counter = counter +1
    

                    

    return combined_branches_components, combined_branches_PDMs, combined_branches_elevations, flow_splits, sensors_attached, sensors_components, merge_components

def checkForStraightPipe(component):
    """for a given component, check if it is a straight pipe

    Args:
        component (Solidworks component): solidworks component to be checked

    Returns:
        Boolean: True if it is a straight pipe, false if not
    """
    testFeature = component.FirstFeature
    points = []
    while testFeature.GetNextFeature != None:
        testFeature = testFeature.GetNextFeature
        if testFeature.GetTypeName2 == "3DProfileFeature":
            sketchFeature = testFeature.GetSpecificFeature2
            points = list(sketchFeature.GetSketchPoints2)
            vectors = []
            ref_point = points[0]
            del points[0]
            for point in points:
                new_vector = [ref_point.X-point.X, ref_point.Y-point.Y, ref_point.Z-point.Z]
                if np.linalg.norm(new_vector)>0.01:
                ##add multiple point Handling!!!!
                    vectors.append(new_vector)

            for vector in vectors:
                if np.linalg.norm(np.cross(vectors[0], vector)) > 10e-6:
                    return False
            break
    
    return True
          
def getPipeDimensions(component):
    """calculates the diameter and length for a given straight pipe

    Args:
        component (SolidWorks component): straight pipe for which the dimensions are needed

    Returns:
        float, float: length and diameter of the pipe in mm
    """
    base_feature = component.FirstFeature
    cylinder_surfaces = []
    plane_surfaces = []
    
    #search for surfaces in the component and categorize them by shape into planar and cylindrical surfaces
    while base_feature.GetNextFeature != None:
        base_feature = base_feature.GetNextFeature
        if base_feature.GetTypeName2 == "SolidBodyFolder":
            base_body_folder = base_feature.GetSpecificFeature2
            bodies = base_body_folder.GetBodies
            for body in bodies:
                faces = body.getFaces
                for face in faces:
                    surface = face.GetSurface
                    if surface.Identity == 4002:
                        cylinder_surfaces.append(surface)
                    elif surface.Identity == 4001:
                        plane_surfaces.append(surface)
    
    
    #compute distance between the two planar surfaces by constructing a connection vector between the root points of the surfaces and taking the dot product with the normal of one of the surfaces
    surface_normal = np.array(plane_surfaces[0].PlaneParams[0:3])
    x_distance = plane_surfaces[0].PlaneParams[3]-plane_surfaces[1].PlaneParams[3]
    y_distance = plane_surfaces[0].PlaneParams[4]-plane_surfaces[1].PlaneParams[4]
    z_distance = plane_surfaces[0].PlaneParams[5]-plane_surfaces[1].PlaneParams[5]
    connection_vector = [x_distance, y_distance, z_distance]
    
    length = np.linalg.norm(surface_normal.dot(connection_vector))
    
    #take the smaller cylindrical radius as inner radius of the pipe
    radius = min(cylinder_surfaces[0].CylinderParams[6], cylinder_surfaces[1].CylinderParams[6])

    
    return 1000*length, 2000*radius

if __name__ == '__main__':

    swApp = connectToSW()
    
    mathUtil = swApp.GetMathUtility
    
    swModel = swApp.ActiveDoc
    
    swModelDocExt = swModel.Extension
    
    swModelView = swModel.ActiveView

    swSelMgr = swModel.SelectionManager
    
    swSelData = swSelMgr.CreateSelectData
    
    swMeasure = swModelDocExt.CreateMeasure
    
    swAttributeDef = swApp.DefineAttribute("Component Reference")
    
    assemblyComponents = swModel.GetComponents(False)
    assembly_top_level = swModel.GetComponents(True)
    
    '''uncomment the next two lines if the assembly should be fully shown before algortihm start'''
    #for component in assemblyComponents:
    #    component.SetVisibility(1, 1)


    print("""Be careful with the N2 assembly, as there are two valves clipping into each other. 
            Supressing one of them makes the algorithm run smoothly, otherwise there will be wrong branches in the result
            The components are 006.000.0341/007.001.0208-1 and  006.000.0333/007.001.0209-1\n""")
    print("Attension!!! Please set current Assembly 'resolved' to in the SolidWorks!!!")
    input("please select all inlets and continue, be careful that the chosen inlet parts are actually part of the flow path being modeled in GT")
    selectedObjectCount = swSelMgr.GetSelectedObjectCount2(-1)
    
    swBaseComponents = []
    
    #fetch all selected components as input components
    for i in range (1, selectedObjectCount+1):
        if swSelMgr.GetSelectedObjectsComponent4(i, -1) not in swBaseComponents:
            swBaseComponents.append(swSelMgr.GetSelectedObjectsComponent4(i, -1))
    
    print("""\nall components where flow ends except for sensors are considered outlets (so also tanks etc.)""")
    input("please select all outlets and continue")
                
    outlets = []
    selectedObjectCount = swSelMgr.GetSelectedObjectCount2(-1)

    #fetch all selected components as outlet components
    for i in range (1, selectedObjectCount+1):
        if swSelMgr.GetSelectedObjectsComponent4(i, -1) not in outlets:
            outlets.append(swSelMgr.GetSelectedObjectsComponent4(i, -1))
    print("""\nonly select sensors which are located at the end of a flow branch, flow sensors in the middle of a flow path will be detected automatically""")
    input("please select all sensors and continue")
    sensors = []
    selectedObjectCount = swSelMgr.GetSelectedObjectCount2(-1)

    #fetch all selected components as outlet components
    for i in range (1, selectedObjectCount+1):
        if swSelMgr.GetSelectedObjectsComponent4(i, -1) not in sensors:
            sensors.append(swSelMgr.GetSelectedObjectsComponent4(i, -1))
            
    input("\nif there are components with special names/PID numbers to consider, select them now as well and continue\n")
    
    special_parts = []
    selectedObjectCount = swSelMgr.GetSelectedObjectCount2(-1)

    #fetch all selected components as outlet components
    for i in range (1, selectedObjectCount+1):
        if swSelMgr.GetSelectedObjectsComponent4(i, -1) not in special_parts:
            special_parts.append(swSelMgr.GetSelectedObjectsComponent4(i, -1))
    
    #Lists of all the components and PDMs
    components = []
    PDMs = []                     
    inlets = []
    inlet_PDMs = []

    
    #Lists of the same components in order of flow
    ordered_elevations = [[0]]
    ordered_components = [[swBaseComponents[0]]]
    ordered_PDMs = [[swBaseComponents[0].Name2.split("/")[-1]]]
    del swBaseComponents[0]
    
    

    for component in assembly_top_level:
        component.SetVisibility(0, 1)
    print("start loading assembly")
    start_time = time.time()
    #get the components and PDM numbers of all the components in the current assembly and append them to the corresponding list
    for component in assemblyComponents:
           
        match = re.search(r"\d{3}\D\d{3}\D\d{4}", component.Name2.split("/")[-1])
        current_PDM_number = ""
        if match:
            current_PDM_number = match.group(0)

        if checkPDM(component):
            if component in swBaseComponents:
                inlets.append(component)
                inlet_PDMs.append(current_PDM_number)
                components.append(component)
                PDMs.append(current_PDM_number)
            elif component != ordered_components[0][0]:
                components.append(component)
                PDMs.append(current_PDM_number)
        print(assemblyComponents.index(component)+1, "/", len(assemblyComponents), " components loaded")
    
    for component in special_parts:
        components.append(component)
        PDMs.append("000.000.000")
    end_time = time.time()
    print("Time taken to load components: ", (end_time-start_time)/60.0, "minutes \n")
    ordered_components[0][0].SetVisibility(1, 1)
    
    

    
    start_time = time.time()
    print("algorithm start\n")
    branchBuildingLoop(components, PDMs, ordered_components, ordered_PDMs, ordered_elevations, inlets, inlet_PDMs, outlets, 0.002, 0.002, 0.01, swMeasure)
    end_time = time.time()
    
    
    print("algorithm took", (end_time-start_time)/60, "minutes to run")


    refined_flowbranches_components, refined_flowbranches_PDMs, refined_elevations, flow_splits, sensors_components, sensors_attached, merge_components = refineFlowBranches(ordered_components, ordered_PDMs, ordered_elevations, inlets, inlet_PDMs, outlets, sensors)


    '''
    
    window = tk.Tk()
    window.title('Local and missing components')

    #control variables for building the input window and modifying the branches
    checked_pdms = []                   #pdm numbers which have been checked and are not in the component database
    checked_components = []             #corresponding components which have been checked and are not in the component database
    is_selected = []                    #list to control which components are highlighted/selected in solidworks
    window_vars = []                    #list of tkinter booleanvariables to get the checkbox states
    local_flags = []                    #flags for control if given components should be present locally or in the database


    #iterate through the flow branches and append all the components and their corresponding control parameters to the given lists
    #is able to handle single branches as well as multiple ones
    for index1 in range(len(refined_flowbranches_PDMs)):
        if type(refined_flowbranches_PDMs[index1]) is list:
            for index2 in range(len(refined_flowbranches_PDMs[index1])):
                
                if refined_flowbranches_PDMs[index1][index2] not in checked_pdms:
                    returned_value, local_flag =  FindLibraryObject(refined_flowbranches_PDMs[index1][index2].split("-")[0], refined_flowbranches_components[index1][index2])
                    
                    if  returned_value == refined_flowbranches_PDMs[index1][index2].split("-")[0]:
                        checked_pdms.append(refined_flowbranches_PDMs[index1][index2])
                        checked_components.append(refined_flowbranches_components[index1][index2])
                        is_selected.append(False)
                        local_flags.append(local_flag)
                        window_vars.append(tk.BooleanVar())
                    
        else:
            if refined_flowbranches_PDMs[index1] not in checked_pdms:
                    returned_value, local_flag =  FindLibraryObject(refined_flowbranches_PDMs[index1].split("-")[0], refined_flowbranches_components[index1])
                    if returned_value == refined_flowbranches_PDMs[index1].split("-")[0]:
                        checked_pdms.append(refined_flowbranches_PDMs[index1])
                        checked_components.append(refined_flowbranches_components[index1])
                        is_selected.append(False)
                        local_flags.append(local_flag)
                        window_vars.append(tk.BooleanVar())

    if len(checked_pdms) > 0:
        local_flags, checked_pdms, checked_components, is_selected, window_vars = map(list, zip(*sorted(zip(local_flags, checked_pdms, checked_components, is_selected, window_vars))))
        row = 0
        column = 0
        #building the checkboxes for the user input about missing components
        for index in range(len(checked_pdms)):
            checkbutton = tk.Checkbutton(window, text=checked_pdms[index] + (" (local)" if local_flags[index] else "            ") , variable=window_vars[index], onvalue=True, offvalue=False, command=functools.partial(checkBoxSelected, checked_components[index], is_selected, index), anchor="w")
            checkbutton.grid(column=column, row=row)
            row += 1
            if row >10:
                column += 1
                row = 0
        
        #button to confirm the selection of components to be deleted
        button = tk.Button(window, text = "confirm selection of Parts to be deleted", command= functools.partial(confirmSelection, window_vars, checked_pdms, checked_components, refined_flowbranches_PDMs, refined_flowbranches_components))
        button.grid(column = 0, row=11 if column > 0 else row+1, columnspan=column+1, sticky='EW')
        window.geometry("")  
        window.mainloop()
    '''
    # createExcelFromComponentList(refined_flowbranches_components, refined_flowbranches_PDMs, merge_components, refined_elevations, flow_splits, inlets, outlets, sensors_components, sensors_attached)

    final_dict = createYAMLFromComponentList(refined_flowbranches_components, refined_flowbranches_PDMs, merge_components, refined_elevations, flow_splits, inlets, outlets, sensors_components, sensors_attached)

    # input("press enter to display full model again:\n")
    # for component in assemblyComponents:
    #     component.SetVisibility(1, 1)

    #input("\nSolidworks Automation is done, press enter when you want the GT automation to start")

    #run the GT-automation script as a separate process
    #be careful that the excel path taken in the PipingAutomation script must be the same as the savepath in the function createExcelFromComponentList in this script!!
    #filename = r"D:\Toolbox\02_Python\01_GT-Automation\100_Piping\PipingAutomation_5.py"
    #with open(filename) as file:
    #    exec(file.read())
